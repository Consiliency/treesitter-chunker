"""Write values as PostgreSQL string literals."""

import json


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
