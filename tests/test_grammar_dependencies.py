"""Inspect loader metadata directly, including foreign formats and truncations."""

import struct

import pytest

from chunker._internal.grammar_dependencies import runtime_dependencies_only


def elf(name=b"libc.so.6", *, tag=1, terminate=True):
    data = bytearray(512)
    data[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHIQQ", data, 16, 3, 62, 1, 0, 64)
    struct.pack_into("<HHH", data, 52, 64, 56, 2)
    strings = b"\0" + name + b"\0"
    data[320 : 320 + len(strings)] = strings
    entries = [(5, 0x10140), (10, len(strings)), (tag, 1)]
    if terminate:
        entries.append((0, 0))
    size = 16 * len(entries)
    struct.pack_into("<II6Q", data, 64, 1, 4, 0, 0x10000, 0, 512, 512, 4096)
    struct.pack_into("<II6Q", data, 120, 2, 4, 192, 0x100C0, 0, size, size, 8)
    for i, entry in enumerate(entries):
        struct.pack_into("<QQ", data, 192 + 16 * i, *entry)
    return data


@pytest.mark.parametrize(
    "name", [b"libc.so.6", b"libstdc++.so.6", b"ld-linux-x86-64.so.2"]
)
def test_elf_exact_runtime_soname(name):
    assert runtime_dependencies_only(bytes(elf(name)), "linux")


@pytest.mark.parametrize(
    "name", [b"libdata.so", b"libc.so.6.1", b"/opt/libc.so.6", b""]
)
def test_elf_other_dependency(name):
    assert not runtime_dependencies_only(bytes(elf(name)), "linux")


@pytest.mark.parametrize(
    "names", [(b"libc.so.6", b"libdata.so"), (b"libdata.so", b"libc.so.6")]
)
def test_elf_checks_every_declared_dependency(names):
    first, second = names
    data = elf(first + b"\0" + second)
    # Add a second DT_NEEDED before the terminator and extend PT_DYNAMIC.
    struct.pack_into("<QQ", data, 240, 1, len(first) + 2)
    struct.pack_into("<QQ", data, 256, 0, 0)
    struct.pack_into("<QQ", data, 152, 80, 80)
    assert not runtime_dependencies_only(bytes(data), "linux")


@pytest.mark.parametrize(
    "tag", [15, 29, 0x7FFFFFFD, 0x7FFFFFFF, 0x6FFFFEFB, 0x6FFFFEFC, 0xDEADBEEF]
)
def test_elf_search_paths_filters_auditors_and_unknown_tags_bypass(tag):
    assert not runtime_dependencies_only(bytes(elf(tag=tag)), "linux")


@pytest.mark.parametrize(
    ("offset", "fmt", "value"),
    [
        (32, "Q", 1000),
        (152, "Q", 512),
        (128, "Q", 193),
        (200, "Q", 0x10200),
        (216, "Q", 513),
        (232, "Q", 20),
        (240, "Q", 5),
    ],
)
def test_elf_malformed_or_ambiguous_dynamic_metadata(offset, fmt, value):
    data = elf()
    struct.pack_into("<" + fmt, data, offset, value)
    assert not runtime_dependencies_only(bytes(data), "linux")


def test_elf_unterminated_tables_bypass():
    assert not runtime_dependencies_only(bytes(elf(terminate=False)), "linux")
    data = elf()
    data[320 + len(b"\0libc.so.6")] = 1
    assert not runtime_dependencies_only(bytes(data), "linux")


def mach(name=b"/usr/lib/libSystem.B.dylib", command=0xC, cpu=0x100000C):
    def dylib(cmd, value):
        length = (24 + len(value) + 1 + 7) & ~7
        return struct.pack("<6I", cmd, length, 24, 0, 0, 0) + value.ljust(
            length - 24, b"\0"
        )

    commands = (
        struct.pack("<II64x", 0x19, 72)
        + dylib(0xD, b"@rpath/libbaml.so")
        + dylib(command, name)
    )
    return struct.pack("<8I", 0xFEEDFACF, cpu, 0, 6, 3, len(commands), 0, 0) + commands


def fat(second):
    first = mach(cpu=0x1000007)
    return (
        struct.pack(">II", 0xCAFEBABE, 2)
        + struct.pack(">5I", 0x1000007, 0, 64, len(first), 3)
        + struct.pack(">5I", 0x100000C, 0, 64 + len(first), len(second), 3)
        + bytes(16)
        + first
        + second
    )


def test_mach_thin_runtime_and_universal_bypass():
    assert runtime_dependencies_only(mach(), "darwin")
    assert runtime_dependencies_only(mach(b"/usr/lib/libc++.1.dylib"), "darwin")
    # Even with only allowed dependencies in both slices, a shared container
    # digest cannot distinguish an arm64 selection from an x86-64 selection.
    assert not runtime_dependencies_only(fat(mach()), "darwin")
    assert not runtime_dependencies_only(
        fat(mach(b"/other/libSystem.B.dylib")), "darwin"
    )


@pytest.mark.parametrize(
    "command", [0x80000018, 0x8000001F, 0x80000023, 0x20, 0x8000001C, 0xDEADBEEF]
)
def test_mach_indirect_loads_search_path_and_unknown_commands(command):
    assert not runtime_dependencies_only(mach(command=command), "darwin")


@pytest.mark.parametrize(
    ("offset", "value"), [(16, 4), (20, 8), (36, 7), (96, 3), (112, 65536)]
)
def test_mach_malformed_commands(offset, value):
    data = bytearray(mach())
    struct.pack_into("<I", data, offset, value)
    assert not runtime_dependencies_only(bytes(data), "darwin")


@pytest.mark.parametrize(
    ("offset", "value"), [(4, 0), (16, 8), (40, 0xFFFFFFFF), (48, 0x100000C)]
)
def test_fat_unreadable_or_unlisted_slice(offset, value):
    data = bytearray(fat(mach()))
    struct.pack_into(">I", data, offset, value)
    assert not runtime_dependencies_only(bytes(data), "darwin")


@pytest.mark.parametrize(
    "directory", [1, 13]
)  # IMAGE_DIRECTORY_ENTRY_IMPORT / DELAY_IMPORT
def test_pe_bypasses_including_delay_load(directory):
    data = bytearray(512)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 64)
    data[64:68] = b"PE\0\0"
    struct.pack_into("<HH12xHH", data, 68, 0x8664, 1, 240, 0x2022)
    struct.pack_into("<H", data, 88, 0x20B)
    struct.pack_into("<I", data, 88 + 108, 16)
    struct.pack_into("<II", data, 88 + 112 + directory * 8, 0x1000, 64)
    assert not runtime_dependencies_only(bytes(data), "win32")


def test_unknown_truncated_and_wrong_platform_images_bypass():
    for system in ("linux", "darwin", "win32", "unknown"):
        for image in (b"", b"other", bytes(elf()[:80]), mach()[:-1], fat(mach())[:-1]):
            assert not runtime_dependencies_only(image, system)
    assert not runtime_dependencies_only(mach(), "linux")
    assert not runtime_dependencies_only(bytes(elf()), "darwin")
