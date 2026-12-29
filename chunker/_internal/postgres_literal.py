"""Write values as PostgreSQL string literals and COPY text."""

import json

_COPY_ESCAPES = {code: f"\\x{code:02x}" for code in range(0x20)} | {
    ord("\0"): "",
    ord("\t"): r"\t",
    ord("\n"): r"\n",
    ord("\r"): r"\r",
    ord("\\"): r"\\",
}


def postgres_literal(value: object) -> str:
    """Return a PostgreSQL string literal, or NULL for None.

    The literal has the form E'...' and only ASCII characters. So the server and psql
    read it the same way with every quoting mode and client encoding. A SET statement
    in the script would not do that: the server parses all statements of one request
    before it runs the first.

    PostgreSQL cannot store a NUL character, so it is left out.
    """
    if value is None:
        return "NULL"
    # The escapes of a JSON string mean the same in an E'...' literal.
    escaped = json.dumps(str(value).replace("\0", ""))[1:-1]
    return "E'" + escaped.replace("'", "''") + "'"


def postgres_json(value: object) -> str:
    """Return a value as a jsonb literal."""
    return postgres_literal(json.dumps(value)) + "::jsonb"


def postgres_copy_text(value: object) -> str:
    r"""Return a value as one cell of the COPY text format, or \N for None.

    The cell has no tab, line end or other control character, and every backslash in it
    is doubled. So a line of cells is never \., which ends the data, and the text \N is
    not read as NULL.

    PostgreSQL cannot store a NUL character, so it is left out.
    """
    if value is None:
        return r"\N"
    return str(value).translate(_COPY_ESCAPES)
