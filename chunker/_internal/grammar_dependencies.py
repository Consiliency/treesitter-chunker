"""Cache eligibility from the load metadata of an admitted grammar image.

Only recognize ordinary linker output. This is a sufficient condition on the
image's declared dependencies, evaluated in addition to native admission and
address ownership. Every unsupported representation bypasses the chunk cache.
"""

from __future__ import annotations

import mmap
import struct
import sys

_ELF_RUNTIME = {
    b"libc.so.6",
    b"libm.so.6",
    b"libstdc++.so.6",
    b"libgcc_s.so.1",
}
_MACH_RUNTIME = {b"/usr/lib/libSystem.B.dylib", b"/usr/lib/libc++.1.dylib"}


def _elf(data: memoryview) -> bool:
    # ELF64 little-endian ET_DYN, x86-64 or AArch64. The loader uses program
    # headers, not sections (a stripped image need not have section headers).
    if bytes(data[:7]) != b"\x7fELF\x02\x01\x01" or len(data) < 64:
        return False
    kind, machine, version, _, phoff = struct.unpack_from("<HHIQQ", data, 16)
    ehsize, entsize, count = struct.unpack_from("<HHH", data, 52)
    if (
        (kind, version, ehsize, entsize) != (3, 1, 64, 56)
        or machine not in (62, 183)
        or phoff < 64
        or not 1 <= count <= 128
        or phoff + count * entsize > len(data)
    ):
        return False
    loads: list[tuple[int, int, int]] = []
    dynamic = None
    previous_end = 0
    for pos in range(phoff, phoff + count * entsize, entsize):
        typ, _, offset, addr, _, size, memsz, _ = struct.unpack_from("<II6Q", data, pos)
        if offset + size > len(data):
            return False
        if typ == 1:  # PT_LOAD, ordered, disjoint even after page rounding.
            page = mmap.PAGESIZE
            if (
                size > memsz
                or addr % page != offset % page
                or addr - addr % page < previous_end
            ):
                return False
            loads.append((addr, offset, size))
            previous_end = addr + memsz
        elif typ == 2:  # PT_DYNAMIC
            if (
                dynamic is not None
                or size != memsz
                or not 0 < size <= 16 * 512
                or size % 16
            ):
                return False
            dynamic = (addr, offset, size)
        elif typ not in (0, 4, 6, 7, *range(0x6474E550, 0x6474E555)):
            return False

    def file_offset(address: int, length: int) -> int | None:
        for start, offset, size in loads:
            if start <= address and address + length <= start + size:
                return offset + address - start
        return None

    if dynamic is None:
        return False
    address, offset, size = dynamic
    if file_offset(address, size) != offset:
        return False
    strings = None
    strsize = None
    needed = []
    for pos in range(offset, offset + size, 16):
        tag, value = struct.unpack_from("<QQ", data, pos)
        if tag == 0:  # DT_NULL terminates the loader's table.
            break
        if tag == 1:
            needed.append(value)
        elif tag == 5 and strings is None:
            strings = value
        elif tag == 10 and strsize is None:
            strsize = value
        elif tag not in _ELF_ORDINARY_TAGS:
            # Includes RPATH/RUNPATH, FILTER/AUXILIARY, AUDIT/DEPAUDIT and
            # unrecognized tags. Only DT_NEEDED may introduce a dependency.
            return False
    else:
        return False
    if strings is None or not strsize:
        return False
    start = file_offset(strings, strsize)
    if start is None or data[start] or data[start + strsize - 1]:
        return False
    loader = b"ld-linux-x86-64.so.2" if machine == 62 else b"ld-linux-aarch64.so.1"
    return all(
        any(
            index + len(name) < strsize
            and data[start + index : start + index + len(name) + 1] == name + b"\0"
            for name in _ELF_RUNTIME | {loader}
        )
        for index in needed
    )


# Standard relocation, symbol, initialization, SONAME and flag tags. GNU
# hash, symbol versioning and relocation counts appear in ordinary system builds.
_ELF_ORDINARY_TAGS = {
    *range(2, 5),
    *range(6, 10),
    *range(11, 15),
    *range(16, 29),
    30,
    32,
    33,
    35,
    36,
    37,
    0x6FFFFEF5,
    0x6FFFFFF0,
    *range(0x6FFFFFF9, 0x70000000),
}


def _mach_slice(data: memoryview) -> bool:
    if bytes(data[:4]) != b"\xcf\xfa\xed\xfe" or len(data) < 32:
        return False
    cpu, _, kind, count, size = struct.unpack_from("<5I", data, 4)
    if (
        cpu not in (0x1000007, 0x100000C)
        or kind != 6  # MH_DYLIB
        or not 1 <= count <= 256
        or 32 + size > len(data)
    ):
        return False
    pos = 32
    end = pos + size
    seen_id = False
    seen_segment = False
    for _ in range(count):
        if pos + 8 > end:
            return False
        command, length = struct.unpack_from("<II", data, pos)
        if length < 8 or length % 8 or pos + length > end:
            return False
        if command in (0xC, 0xD):  # LC_LOAD_DYLIB / LC_ID_DYLIB
            if length < 24:
                return False
            (name_offset,) = struct.unpack_from("<I", data, pos + 8)
            if name_offset != 24 or name_offset >= length:
                return False
            name = bytes(
                data[pos + name_offset : pos + min(length, name_offset + 1024)]
            )
            name, terminator, _padding = name.partition(b"\0")
            if not name or not terminator:
                return False
            if command == 0xC and name not in _MACH_RUNTIME:
                return False
            if command == 0xD:
                if seen_id:
                    return False
                seen_id = True
        elif command == 0x19:  # LC_SEGMENT_64, 80 bytes per section_64
            if (
                length < 72
                or length != 72 + 80 * struct.unpack_from("<I", data, pos + 64)[0]
            ):
                return False
            seen_segment = True
        elif command == 0x32:  # LC_BUILD_VERSION, 8 bytes per build_tool_version
            if (
                length < 24
                or length != 24 + 8 * struct.unpack_from("<I", data, pos + 20)[0]
            ):
                return False
        elif _MACH_METADATA.get(command) != length:
            # Weak, re-export, upward and lazy loads, LC_RPATH and unknown
            # commands all bypass. LC_ID_DYLIB only names this image itself.
            return False
        pos += length
    return pos == end and seen_id and seen_segment


# Fixed-size metadata commands, keyed by load_command.cmd.
_MACH_METADATA = {
    0x2: 24,  # SYMTAB
    0xB: 80,  # DYSYMTAB
    0x1B: 24,  # UUID
    0x1D: 16,  # CODE_SIGNATURE
    0x24: 16,  # VERSION_MIN_MACOSX
    0x26: 16,  # FUNCTION_STARTS
    0x29: 16,  # DATA_IN_CODE
    0x2A: 16,  # SOURCE_VERSION
    0x22: 48,  # DYLD_INFO
    0x80000022: 48,  # DYLD_INFO_ONLY
    0x80000033: 16,  # DYLD_EXPORTS_TRIE
    0x80000034: 16,  # DYLD_CHAINED_FIXUPS
}


def _mach(data: memoryview) -> bool:
    if bytes(data[:4]) != b"\xca\xfe\xba\xbe":
        return _mach_slice(data)
    (count,) = struct.unpack_from(">I", data, 4)
    end = 8 + 20 * count
    if not 1 <= count <= 16 or end > len(data):
        return False
    previous_end = end
    for pos in range(8, end, 20):
        cpu, subtype, offset, size, align = struct.unpack_from(">5I", data, pos)
        if (
            align > 20
            or offset % (1 << align)
            or offset < previous_end
            or offset + size > len(data)
            or size < 32
        ):
            return False
        # dyld can recognize an extra architecture entry in header padding.
        if pos == 8 and any(data[end : min(end + 20, offset)]):
            return False
        member = data[offset : offset + size]
        if struct.unpack_from("<II", member, 4) != (cpu, subtype) or not _mach_slice(
            member
        ):
            return False
        previous_end = offset + size
    return True


def runtime_dependencies_only(
    image: mmap.mmap | bytes, platform: str = sys.platform
) -> bool:
    """Whether the private image declares only known platform runtime imports."""
    with memoryview(image) as data:
        try:
            if platform == "linux":
                return _elf(data)
            if platform == "darwin":
                return _mach(data)
        except (struct.error, OverflowError):
            pass
    # In particular, PE ordinary imports alone miss delay imports and export
    # forwarders. Leave PE images without a new identity.
    return False
