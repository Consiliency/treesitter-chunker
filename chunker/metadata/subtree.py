"""Facts about a chunk and the chunks inside it, from one walk through their nodes."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Iterable
from typing import Any

from tree_sitter import Node

# For each kind of fact, the types of the nodes that have it and what reads it from them.
Readers = dict[str, tuple[frozenset[str], Callable[[Node, bytes], Iterable[Any]]]]

# What identifies a node in one tree. A view of the tree with an offset has the same IDs.
NodeKey = tuple[int, int, int]


def node_key(node: Node) -> NodeKey:
    """Return the key of a node, which is only valid while its tree exists."""
    return node.id, node.start_byte, node.end_byte


class SubtreeFacts:
    """The facts of a node and of everything inside it, in the order of the syntax tree.

    A subtree is one range in that order. So the facts of a chunk inside the node are a
    range too, and need no walk of their own. The facts hold nodes only until they are
    read, and are only valid for the tree of ``root``.
    """

    def __init__(
        self,
        root: Node,
        source: bytes,
        readers: Readers,
        is_chunk: Callable[[str], bool] | None = None,
    ) -> None:
        self._root = root  # The IDs of its nodes stay unique while the tree exists.
        self._ranges: dict[NodeKey, tuple[int, int]] = {}
        self._facts: dict[str, tuple[list[int], list[Any]]] = {
            kind: ([], []) for kind in readers
        }
        # For each type of node, whether it can be a chunk, and what to read from it.
        types: dict[str, tuple[bool, list[Any]]] = {}
        opened: list[tuple[NodeKey, int]] = []
        place = 0
        # An entry without a node ends the last range in ``opened``.
        pending: list[Node | None] = [root]
        while pending:
            node = pending.pop()
            if node is None:
                key, first = opened.pop()
                self._ranges[key] = (first, place)
                continue
            kind = node.type
            known = types.get(kind)
            if known is None:
                known = types[kind] = (
                    is_chunk is not None and is_chunk(kind),
                    [
                        (read, *self._facts[name])
                        for name, (kinds, read) in readers.items()
                        if kind in kinds
                    ],
                )
            can_be_chunk, reads = known
            if can_be_chunk or place == 0:
                opened.append((node_key(node), place))
                pending.append(None)
            for read, places, values in reads:
                for value in read(node, source):
                    places.append(place)
                    values.append(value)
            place += 1
            pending.extend(reversed(node.children))

    def within(self, kind: str, node: Node) -> list[Any] | None:
        """Return the facts in ``node``, or None if this walk did not note its range."""
        found = self._ranges.get(node_key(node))
        if found is None:
            return None
        places, values = self._facts[kind]
        first, end = found
        return values[bisect_left(places, first) : bisect_left(places, end)]
