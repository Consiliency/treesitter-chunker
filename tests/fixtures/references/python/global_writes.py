def initialize():
    global created, PathType, pair, Variant, action
    created = 7
    from pathlib import Path as PathType

    pair, _other = (1, 2)

    class Variant:
        pass

    def action():
        pass


def read():
    return created


def shadow():
    created = 8
    return created


def incomplete(items):
    global declared, branched, looped, tried, matched, combined, repeated  # noqa: PLW0602
    global doubled, imported_twice, existing, via_alias, captured, written
    if items:
        branched = 1
    for looped in items:
        pass
    try:
        tried = 1
    finally:
        pass
    match items:
        case [matched]:
            pass
    combined = 1
    repeated = 1
    repeated = 2
    doubled, doubled = (1, 2)  # noqa: PLW0128
    import os as imported_twice, sys as imported_twice  # noqa: E401, F811

    existing = 1
    via_alias = 1
    captured = 1
    written = 1


def compete():
    global combined, written
    combined = 2
    if written := 1:
        pass


existing = 9
type via_alias = int
match (1,):
    case (captured,):
        pass


def shadow_capture(value):
    match value:
        case created:
            return created


class Private:
    def initialize(self):
        global __hidden
        __hidden = 5


def outer():
    global nested  # noqa: PLW0602

    def inner():
        global nested
        nested = 3

    return inner


def ordinary():
    global __hidden
    __hidden = 4


def selectors(obj, values):
    global created  # noqa: PLW0602
    obj.created = values[0]
    values[created] = 2


def generic[created]():
    return created


class Generic[created]:
    def reader(self):
        return created


def class_competitor():
    global contested
    contested = 1


class AlsoWrites:
    global contested
    contested = 2


def guarded(values):
    global via_match, via_loop
    match values:
        case [value]:
            via_match = value
    while values:
        via_loop = values.pop()
