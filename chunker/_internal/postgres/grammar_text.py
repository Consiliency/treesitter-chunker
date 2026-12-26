"""Rewrite PostgreSQL text into a form that the ``postgres`` grammar can read.

The grammar misreads some valid text. The rewritten copy has the same length and
the same line breaks, so spans found in it are valid in the original. Use it only
for parsing, and read names and bodies from the original.
"""

from __future__ import annotations

import re
import string

# To PostgreSQL, every byte above 127 is a letter in a name or a dollar tag. The
# grammar knows only some letters, and splits a name at the others. Bytes that
# continue a UTF-8 character get different letters, so that different tags stay
# different. The first byte becomes "_", which keeps the result from being a keyword.
_LETTERS = (string.ascii_letters + string.digits).encode()
_TO_ASCII = bytes(
    (
        byte
        if byte < 0x80
        else _LETTERS[byte - 0x80] if byte - 0x80 < len(_LETTERS) else ord("_")
    )
    for byte in range(256)
)
_BYTE_ORDER_MARK = b"\xef\xbb\xbf"

# The grammar has no U&'...' strings. Without the prefix they are plain strings.
# Both patterns are safe inside another string, comment or body: they never change
# where one ends.
_UNICODE_PREFIX = re.compile(rb"\bU&(?=')", re.IGNORECASE)
_UNICODE_ESCAPE = re.compile(
    rb"(\bU&'(?:[^']++|'')*+')(\s*+UESCAPE\s*+'[^'\r\n]')", re.IGNORECASE
)


def to_grammar_text(source: bytes) -> bytes:
    """Return text of the same length for the `postgres` grammar to parse."""
    text = source.translate(_TO_ASCII)
    if source.startswith(_BYTE_ORDER_MARK):
        text = b"   " + text[3:]
    text = _UNICODE_ESCAPE.sub(
        lambda match: match[1] + re.sub(rb"[^\r\n]", b" ", match[2]), text
    )
    return _UNICODE_PREFIX.sub(b"  ", text)
