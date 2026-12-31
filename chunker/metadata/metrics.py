"""Code complexity metrics implementation."""

from abc import ABC
from bisect import bisect_left
from collections.abc import Callable

from tree_sitter import Node

from chunker.interfaces.metadata import ComplexityAnalyzer, ComplexityMetrics

from .subtree import NodeKey, node_key


_FUNCTIONS = frozenset(
    {"function_declaration", "function_definition", "method_definition"}
)
_CALLS = frozenset({"call_expression", "function_call", "method_call"})
# As the node itself, these do not count for the nesting depth.
_UNCOUNTED = frozenset({"class_definition", "function_definition", "method_definition"})


def _is_decision(analyzer: "BaseComplexityAnalyzer", node: Node) -> bool:
    """Check if a node with the type of a decision point is one."""
    if node.type not in {"binary_expression", "logical_expression"}:
        return True
    operator_node = analyzer._find_operator_node(node)
    return operator_node is not None and operator_node.type in {"and", "or", "&&", "||"}


class _Complexity:
    """What counts for the complexity of a node and of each chunk inside it.

    The nodes have their numbers in the order of the syntax tree, so what is in a chunk
    is one range of each list.
    """

    def __init__(
        self,
        analyzer: "BaseComplexityAnalyzer",
        root: Node,
        is_chunk: Callable[[str], bool] | None = None,
    ) -> None:
        self._root = root  # The IDs of its nodes stay unique while the tree exists.
        # For each chunk, its first node, its end, the two levels around it, and whether
        # it counts for its own nesting depth.
        self._chunks: dict[NodeKey, tuple[int, int, int, int, bool]] = {}
        self._decisions: list[int] = []
        self._weighted: list[int] = []
        self._weights: list[int] = []
        # Each call of a name in a function whose name has the same type, and the first
        # node of the innermost such function.
        self._recursive: list[int] = []
        self._callers: list[int] = []
        self._nesting: list[int] = []
        self._depths: list[int] = []
        opened: list[tuple[NodeKey, int, int, int, bool]] = []
        place = 0
        # For each type of node: can it be a chunk, is it a decision, its weight, and
        # does it increase the nesting?
        types: dict[str, tuple[bool, bool, int, bool]] = {}
        # Each node with its cognitive level, its nesting depth, and the first nodes of
        # the functions around it, by the type of their name. An entry without a node
        # ends the last chunk in ``opened``.
        pending: list[tuple[Node | None, int, int, dict[str, int]]] = [(root, 0, 0, {})]
        while pending:
            node, level, depth, functions = pending.pop()
            if node is None:
                key, first, level, depth, counts = opened.pop()
                self._chunks[key] = (first, place, level, depth, counts)
                continue
            kind = node.type
            known = types.get(kind)
            if known is None:
                known = types[kind] = (
                    is_chunk is not None and is_chunk(kind),
                    kind in analyzer._decision_points and kind != "else_clause",
                    analyzer._cognitive_factors.get(kind, 0),
                    analyzer._increases_nesting(kind),
                )
            can_be_chunk, decides, weight, nests = known
            if can_be_chunk or place == 0:
                counts = nests and kind not in _UNCOUNTED
                opened.append((node_key(node), place, level, depth, counts))
                pending.append((None, 0, 0, functions))
            if decides and _is_decision(analyzer, node):
                self._decisions.append(place)
            if weight > 0:
                self._weighted.append(place)
                self._weights.append(weight + level)
                level += nests
            if nests:
                depth += 1
                self._nesting.append(place)
                self._depths.append(depth)
            if kind in _CALLS and (name := analyzer._find_name_node(node)) is not None:
                caller = functions.get(name.type)
                if caller is not None:
                    self._recursive.append(place)
                    self._callers.append(caller)
            elif (
                kind in _FUNCTIONS
                and (name := analyzer._find_name_node(node)) is not None
            ):
                functions = {**functions, name.type: place}
            place += 1
            pending.extend(
                [(child, level, depth, functions) for child in reversed(node.children)]
            )
        self._recursion = analyzer._cognitive_factors.get("recursive_call", 1)

    def within(self, node: Node) -> tuple[int, int, int] | None:
        """Return the cyclomatic and cognitive complexity and the nesting depth."""
        chunk = self._chunks.get(node_key(node))
        if chunk is None:
            return None
        first, end, level, depth, counts = chunk

        def part(places: list[int]) -> slice:
            return slice(bisect_left(places, first), bisect_left(places, end))

        decisions = part(self._decisions)
        weights = self._weights[part(self._weighted)]
        callers = self._callers[part(self._recursive)]
        nesting = part(self._nesting)
        depths = self._depths[nesting]
        if depths and not counts and self._nesting[nesting.start] == first:
            del depths[0]
            depth += 1
        return (
            1 + decisions.stop - decisions.start,
            sum(weights)
            - len(weights) * level
            + self._recursion * sum(caller >= first for caller in callers),
            max(depths, default=depth) - depth,
        )


class BaseComplexityAnalyzer(ComplexityAnalyzer, ABC):
    """Base implementation for calculating code complexity metrics."""

    # What ``_read_ahead`` found.
    _read_ahead_complexity: _Complexity | None = None

    def __init__(self, language: str):
        """
        Initialize the complexity analyzer.

        Args:
            language: Programming language name
        """
        self.language = language
        self._decision_points = self._get_decision_point_types()
        self._cognitive_factors = self._get_cognitive_complexity_factors()

    def _read_ahead(
        self, node: Node, _source: bytes, is_chunk: Callable[[str], bool]
    ) -> None:
        """Read what counts in ``node`` and in the chunks inside it in one walk.

        Without this, each method walks through all nodes of each chunk again. Call
        ``_forget`` before using this object for another tree.
        """
        self._read_ahead_complexity = _Complexity(self, node, is_chunk)

    def _forget(self) -> None:
        """Drop what ``_read_ahead`` found."""
        self._read_ahead_complexity = None

    def _numbers_read_ahead(self, node: Node) -> tuple[int, int, int] | None:
        """Return the three numbers of ``node`` if they were read ahead."""
        ahead = self._read_ahead_complexity
        return None if ahead is None else ahead.within(node)

    @staticmethod
    def _get_decision_point_types() -> set[str]:
        """
        Get node types that represent decision points.

        Returns:
            Set of node type names
        """
        return {
            "if_statement",
            "if_expression",
            "elif_clause",
            "else_clause",
            "while_statement",
            "while_expression",
            "for_statement",
            "for_expression",
            "for_in_statement",
            "do_statement",
            "do_while_statement",
            "switch_statement",
            "switch_expression",
            "case_statement",
            "case_clause",
            "conditional_expression",
            "ternary_expression",
            "try_statement",
            "catch_clause",
            "except_clause",
            "match_statement",
            "match_expression",
            "and",
            "or",
            "binary_expression",
            "logical_and",
            "logical_or",
        }

    @staticmethod
    def _get_cognitive_complexity_factors() -> dict[str, int]:
        """
        Get cognitive complexity weights for different constructs.

        Returns:
            Mapping of node types to complexity weights
        """
        return {
            "if_statement": 1,
            "elif_clause": 1,
            "else_clause": 0,
            "while_statement": 1,
            "for_statement": 1,
            "do_statement": 1,
            "switch_statement": 1,
            "case_statement": 0,
            "match_statement": 1,
            "try_statement": 1,
            "catch_clause": 1,
            "except_clause": 1,
            "and": 1,
            "or": 1,
            "logical_and": 1,
            "logical_or": 1,
            "conditional_expression": 1,
            "ternary_expression": 1,
            "recursive_call": 1,
        }

    def calculate_cyclomatic_complexity(self, node: Node) -> int:
        """
        Calculate cyclomatic complexity (McCabe complexity).

        Formula: M = E - N + 2P
        Simplified: Count decision points + 1

        Args:
            node: AST node

        Returns:
            Cyclomatic complexity score
        """
        if (found := self._numbers_read_ahead(node)) is not None:
            return found[0]
        complexity = 1
        # In these walks a list has the nodes that come next, so a deep tree cannot
        # exceed Python's recursion limit.
        pending = [node]
        while pending:
            n = pending.pop()
            if n.type in self._decision_points:
                if n.type == "else_clause":
                    pass
                elif n.type in {"binary_expression", "logical_expression"}:
                    operator_node = self._find_operator_node(n)
                    if operator_node and operator_node.type in {
                        "and",
                        "or",
                        "&&",
                        "||",
                    }:
                        complexity += 1
                else:
                    complexity += 1
            pending.extend(n.children)
        return complexity

    def calculate_cognitive_complexity(self, node: Node) -> int:
        """
        Calculate cognitive complexity.

        Considers nesting level and type of control structures.

        Args:
            node: AST node

        Returns:
            Cognitive complexity score
        """
        if (found := self._numbers_read_ahead(node)) is not None:
            return found[1]
        complexity = 0
        pending: list[tuple[Node, int, set[str]]] = [(node, 0, set())]
        while pending:
            n, nesting_level, parent_types = pending.pop()
            current_nesting = nesting_level
            increment = 0
            if n.type in self._cognitive_factors:
                base_increment = self._cognitive_factors[n.type]
                if base_increment > 0:
                    increment = base_increment + nesting_level
                    complexity += increment
                    if self._increases_nesting(n.type):
                        current_nesting += 1
            if self._is_recursive_call(n, parent_types):
                complexity += self._cognitive_factors.get("recursive_call", 1)
            current_types = parent_types
            if n.type in {
                "function_definition",
                "method_definition",
                "function_declaration",
            }:
                name_node = self._find_name_node(n)
                if name_node:
                    current_types = {*parent_types, name_node.type}
            pending.extend([(c, current_nesting, current_types) for c in n.children])
        return complexity

    def calculate_nesting_depth(self, node: Node) -> int:
        """
        Calculate maximum nesting depth.

        Args:
            node: AST node

        Returns:
            Maximum nesting level
        """
        if (found := self._numbers_read_ahead(node)) is not None:
            return found[2]
        max_depth = 0
        is_root = node.type in {
            "function_definition",
            "method_definition",
            "class_definition",
        }
        pending = [(node, 0)]
        while pending:
            n, current_depth = pending.pop()
            if self._increases_nesting(n.type) and not is_root:
                current_depth += 1
                max_depth = max(max_depth, current_depth)
            is_root = False
            pending.extend([(child, current_depth) for child in n.children])
        return max_depth

    def count_logical_lines(self, node: Node, source: bytes) -> int:
        """
        Count logical lines of code.

        Args:
            node: AST node
            source: Source code bytes

        Returns:
            Number of logical lines
        """
        text = source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
        if self.language == "python":
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        logical_lines = 0
        in_multiline_comment = False
        in_multiline_string = False
        string_delimiter = None
        for line in text.split("\n"):
            stripped_line = line.strip()
            if not stripped_line:
                continue
            if not in_multiline_string:
                if stripped_line.startswith(('"""', "'''")) and len(stripped_line) > 3:
                    string_delimiter = stripped_line[:3]
                    in_multiline_string = True
                    if stripped_line.count(string_delimiter) >= 2:
                        in_multiline_string = False
                        logical_lines += 1
                    continue
                if stripped_line in {'"""', "'''"}:
                    string_delimiter = stripped_line
                    in_multiline_string = True
                    continue
            else:
                if string_delimiter in stripped_line:
                    in_multiline_string = False
                continue
            if "/*" in stripped_line and not in_multiline_string:
                in_multiline_comment = True
            if "*/" in stripped_line and in_multiline_comment:
                in_multiline_comment = False
                continue
            if in_multiline_comment:
                continue
            if self._is_comment_line(line):
                continue
            logical_lines += 1
        return logical_lines

    def analyze_complexity(
        self,
        node: Node,
        source: bytes,
    ) -> ComplexityMetrics:
        """
        Perform complete complexity analysis.

        Args:
            node: AST node
            source: Source code bytes

        Returns:
            All complexity metrics
        """
        end = node.end_byte
        span = source[node.start_byte : end]
        lines_of_code = 1 + span.count(b"\n")
        if self.language == "python":
            lines_of_code += span.count(b"\r") - span.count(b"\r\n")
            # A final comment can include the CR but exclude the LF of a CRLF.
            # That ending is complete on the next byte, outside this node.
            if span.endswith(b"\r") and source[end : end + 1] == b"\n":
                lines_of_code -= 1
        return ComplexityMetrics(
            cyclomatic=self.calculate_cyclomatic_complexity(node),
            cognitive=self.calculate_cognitive_complexity(node),
            nesting_depth=self.calculate_nesting_depth(node),
            lines_of_code=lines_of_code,
            logical_lines=self.count_logical_lines(node, source),
        )

    @staticmethod
    def _find_operator_node(node: Node) -> Node | None:
        """Find operator node in binary expression."""
        for child in node.children:
            if child.type in {"and", "or", "&&", "||", "operator"}:
                return child
        return None

    @staticmethod
    def _increases_nesting(node_type: str) -> bool:
        """Check if node type increases nesting level."""
        return node_type in {
            "if_statement",
            "while_statement",
            "for_statement",
            "do_statement",
            "switch_statement",
            "try_statement",
            "function_definition",
            "method_definition",
            "class_definition",
            "with_statement",
            "match_statement",
            "block_statement",
            "lambda_expression",
            "arrow_function",
        }

    def _is_recursive_call(
        self,
        node: Node,
        parent_function_names: set[str],
    ) -> bool:
        """Check if node is a recursive function call."""
        if node.type not in {
            "call_expression",
            "function_call",
            "method_call",
        }:
            return False
        name_node = self._find_name_node(node)
        return bool(name_node and name_node.type in parent_function_names)

    @staticmethod
    def _find_name_node(node: Node) -> Node | None:
        """Find name/identifier node."""
        for child in node.children:
            if child.type in {"identifier", "function_name", "method_name"}:
                return child
        return None

    @staticmethod
    def _is_comment_line(line: str) -> bool:
        """Check if line is a comment."""
        line = line.strip()
        return line.startswith(("//", "#", "--", "*", "/*", "*/", '"' * 3, "'" * 3))
