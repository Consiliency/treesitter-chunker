"""Tests for exclusive and thread-local parser acquisition."""

import logging
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event, Lock, Thread

import pytest
from tree_sitter import Range

from chunker._internal.factory import (
    _WHOLE_DOCUMENT_RANGES,
    ParserConfig,
    ParserFactory,
)
from chunker._internal.registry import LanguageRegistry
from chunker.exceptions import ParserConfigError
from chunker.parser import get_parser


def _factory() -> ParserFactory:
    return ParserFactory(
        LanguageRegistry(Path(__file__).parent.parent / "build" / "my-languages.so")
    )


def test_lease_removes_parser_from_idle_containers() -> None:
    factory = _factory()

    with factory.acquire_parser("python") as parser:
        pool = factory._get_pool("python")
        assert parser not in factory._cache.cache.values()
        assert parser not in pool.pool.queue

    pool = factory._get_pool("python")
    idle_parsers = [*factory._cache.cache.values(), *pool.pool.queue]
    assert idle_parsers.count(parser) == 1


def test_public_get_parser_is_thread_local() -> None:
    same_thread_first = get_parser("python")
    same_thread_second = get_parser("python")
    assert same_thread_first is same_thread_second

    barrier = Barrier(3)

    def parser_from_worker():
        parser = get_parser("python")
        barrier.wait()
        return parser

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(parser_from_worker)
        second = executor.submit(parser_from_worker)
        barrier.wait()
        assert first.result() is not second.result()


def test_configured_lease_is_not_reused() -> None:
    factory = _factory()

    with factory.acquire_parser("python", ParserConfig()) as parser:
        first = parser
    with factory.acquire_parser("python") as parser:
        assert parser is not first


@pytest.mark.parametrize("leased", [False, True], ids=["public", "leased"])
@pytest.mark.parametrize("language", ["python", "grammar_not_available"])
@pytest.mark.parametrize(
    "config",
    [
        ParserConfig(timeout_ms=0),
        ParserConfig(timeout_ms=1),
        ParserConfig(logger=logging.getLogger("parser-config-contract")),
        ParserConfig(timeout_ms=-1),
    ],
    ids=["timeout-zero", "timeout-positive", "logger", "malformed-timeout"],
)
def test_unsupported_options_reject_actual_parser_requests(config, leased, language):
    fixture = Path(__file__).parent / "fixtures/boundary_ir/repos/python/app/service.py"
    source = fixture.read_bytes()
    baseline = get_parser("python").parse(source)
    assert baseline.root_node.child_count > 0 and not baseline.root_node.has_error
    factory = _factory()
    with pytest.raises(
        ParserConfigError, match="Invalid parser configuration"
    ) as error:
        if leased:
            with factory.acquire_parser(language, config) as parser:
                parser.parse(source)
        else:
            get_parser(language, config).parse(source)
    option = "timeout_ms" if config.timeout_ms is not None else "logger"
    assert error.value.config_name == option
    assert error.value.value == getattr(config, option)
    if option == "logger":
        assert "logging" in error.value.reason
    elif config.timeout_ms < 0:
        assert "non-negative" in error.value.reason
    else:
        assert "omit" in error.value.reason
    tree = get_parser("python").parse(source)
    assert tree.root_node.child_count > 0
    assert not tree.root_node.has_error
    with factory.acquire_parser("python") as parser:
        restored = parser.parse(source)
    assert restored.root_node.child_count > 0 and not restored.root_node.has_error


def test_configured_range_parses_real_fixture():
    source = (
        Path(__file__).parent / "fixtures/boundary_ir/repos/python/app/service.py"
    ).read_bytes()
    selected = Range(
        start_point=(0, 0),
        end_point=(source.count(b"\n"), 0),
        start_byte=0,
        end_byte=len(source),
    )
    factory = _factory()
    with factory.acquire_parser(
        "python", ParserConfig(included_ranges=[selected])
    ) as parser:
        tree = parser.parse(source)
        assert parser.included_ranges == [selected]
    assert tree.root_node.child_count > 0 and not tree.root_node.has_error
    assert tree.root_node.text == source


_TWO_LINES = b"one = 1\ntwo = 2\n"
_SECOND_LINE = Range((1, 0), (2, 0), 8, len(_TWO_LINES))


def _idle(factory: ParserFactory, language: str = "python") -> list:
    return [
        *factory._cache.cache.values(),
        *factory._get_pool(language).pool.queue,
    ]


def _assert_whole_document(parser) -> None:
    tree = parser.parse(_TWO_LINES)
    assert tree.root_node.text == _TWO_LINES
    assert not tree.root_node.has_error


@pytest.mark.parametrize("idle_path", ["cache", "pool"])
def test_clean_lease_parser_is_reused(idle_path):
    factory = _factory()
    held = factory.acquire_parser("python") if idle_path == "pool" else None
    with factory.acquire_parser("python") as parser:
        _assert_whole_document(parser)
        if held is not None:
            held.release()
    assert _idle(factory)[-1] is parser
    other = factory.acquire_parser("python") if idle_path == "pool" else None
    with factory.acquire_parser("python") as again:
        assert again is parser
        _assert_whole_document(again)
    if other is not None:
        other.release()


@pytest.mark.parametrize("idle_path", ["cache", "pool"])
def test_included_ranges_do_not_carry_into_next_lease(idle_path):
    factory = _factory()
    held = factory.acquire_parser("python") if idle_path == "pool" else None
    with factory.acquire_parser("python") as parser:
        parser.included_ranges = [_SECOND_LINE]
        assert parser.parse(_TWO_LINES).root_node.text == _TWO_LINES[8:]
        parser.reset()
        assert parser.parse(_TWO_LINES).root_node.text == _TWO_LINES[8:]
        if held is not None:
            held.release()
    assert parser not in _idle(factory)
    other = factory.acquire_parser("python") if idle_path == "pool" else None
    with factory.acquire_parser("python") as again:
        assert again is not parser
        _assert_whole_document(again)
    if other is not None:
        other.release()


@pytest.mark.parametrize("mutation", ["logger", "language", "absent-language"])
def test_parser_mutations_do_not_carry_into_next_lease(mutation):
    factory = _factory()
    calls = []
    with factory.acquire_parser("python") as parser:
        original = parser.language
        if mutation == "logger":
            parser.logger = lambda *args: calls.append(args)
        elif mutation == "language":
            with factory.acquire_parser("javascript") as other:
                parser.language = other.language
        else:
            parser.language = None
    assert parser not in _idle(factory)
    with factory.acquire_parser("python") as again:
        assert again is not parser
        assert again.language == original
        assert again.logger is None
        _assert_whole_document(again)
    calls.clear()


@pytest.mark.parametrize("idle_path", ["cache", "pool"])
def test_lease_released_after_clear_cache_is_discarded(idle_path):
    factory = _factory()
    with factory.acquire_parser("python") as stale:
        factory.clear_cache()
        if idle_path == "pool":
            with factory.acquire_parser("python") as newer:
                pass
    idle = _idle(factory)
    assert stale not in idle
    if idle_path == "pool":
        assert idle == [newer]
    with factory.acquire_parser("python") as again:
        assert again is not stale
        _assert_whole_document(again)


def test_exceptional_release_reuses_clean_and_discards_contaminated():
    factory = _factory()
    with pytest.raises(ValueError, match="clean"):
        with factory.acquire_parser("python") as clean:
            raise ValueError("clean")
    with pytest.raises(ValueError, match="dirty"):
        with factory.acquire_parser("python") as dirty:
            assert dirty is clean
            dirty.included_ranges = [_SECOND_LINE]
            raise ValueError("dirty")
    assert dirty not in _idle(factory)
    with factory.acquire_parser("python") as again:
        assert again is not dirty
        _assert_whole_document(again)


def test_configured_range_lease_is_discarded_and_release_is_idempotent():
    factory = _factory()
    lease = factory.acquire_parser(
        "python", ParserConfig(included_ranges=[_SECOND_LINE])
    )
    with lease as parser:
        assert parser.parse(_TWO_LINES).root_node.text == _TWO_LINES[8:]
    lease.release()
    assert parser not in _idle(factory)
    with pytest.raises(RuntimeError, match="already been released"):
        lease.__enter__()
    with factory.acquire_parser("python") as again:
        assert again is not parser
        _assert_whole_document(again)


def test_lease_does_not_resume_previous_callers_cancelled_parse():
    factory = _factory()
    long_source = b"first = 123456\n" * 800

    with factory.acquire_parser("python") as parser:
        with pytest.raises(ValueError, match="Parsing failed"):
            parser.parse(
                lambda offset, point: long_source[offset : offset + 512],
                progress_callback=lambda offset, has_error: offset > 100,
            )

    source = b"def clean():\n    return 3\n"
    with factory.acquire_parser("python") as next_parser:
        root = next_parser.parse(source).root_node
        assert not root.has_error
        assert root.end_byte == len(source)
        assert [child.type for child in root.named_children] == ["function_definition"]


_BOUNDED_WAIT_SECONDS = 2.0


def _overlap_release(factory: ParserFactory, lease) -> int:
    """Overlap two release() calls without depending on factory._lock."""
    original_release = factory._release_parser
    entered = Event()
    allow_finish = Event()
    call_lock = Lock()
    release_calls = 0
    worker_errors: list[BaseException] = []

    def paused_release(*args, **kwargs):
        nonlocal release_calls
        with call_lock:
            release_calls += 1
            call_num = release_calls
        if call_num == 1:
            entered.set()
            if not allow_finish.wait(timeout=_BOUNDED_WAIT_SECONDS):
                raise TimeoutError("Timed out waiting for overlapping release")
        return original_release(*args, **kwargs)

    def worker_release() -> None:
        try:
            lease.release()
        except BaseException as exc:  # pragma: no cover - surfaced below
            worker_errors.append(exc)

    factory._release_parser = paused_release
    worker = Thread(target=worker_release, daemon=True)
    try:
        worker.start()
        assert entered.wait(
            timeout=_BOUNDED_WAIT_SECONDS
        ), "Worker did not enter factory._release_parser"
        lease.release()
    finally:
        allow_finish.set()
        worker.join(timeout=_BOUNDED_WAIT_SECONDS)
        factory._release_parser = original_release

    assert not worker.is_alive(), "Worker thread did not finish within bounded join"
    assert not worker_errors, f"Worker failed during release: {worker_errors!r}"
    return release_calls


def _assert_single_live_ownership(
    factory: ParserFactory,
    parser,
    *,
    expected_count: int = 1,
) -> None:
    held = [factory.acquire_parser("python") for _ in range(3)]
    try:
        parsers = [lease.__enter__() for lease in held]
        assert len({id(p) for p in parsers}) == len(parsers)
        assert sum(p is parser for p in parsers) == expected_count
    finally:
        for lease in held:
            lease.release()


@pytest.mark.parametrize("idle_path", ["cache", "pool"])
def test_overlapping_release_returns_parser_once(idle_path):
    factory = _factory()
    lease = factory.acquire_parser("python")
    parser = lease.__enter__()
    if idle_path == "pool":
        with factory.acquire_parser("python") as other:
            assert other is not parser

    release_calls = _overlap_release(factory, lease)

    assert _idle(factory).count(parser) == 1
    _assert_single_live_ownership(factory, parser, expected_count=1)
    assert release_calls == 1
    lease.release()
    assert _idle(factory).count(parser) == 1
    with pytest.raises(RuntimeError, match="already been released"):
        lease.__enter__()


@pytest.mark.parametrize("idle_path", ["cache", "pool"])
def test_logging_reentrant_release_returns_parser_once(idle_path):
    factory = _factory()
    lease = factory.acquire_parser("python")
    parser = lease.__enter__()
    if idle_path == "pool":
        with factory.acquire_parser("python") as other:
            assert other is not parser

    factory_logger = logging.getLogger("chunker._internal.factory")
    previous_level = factory_logger.level
    reentered = False
    reentered_enter_raised = False

    class ReentrantReleaseHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            nonlocal reentered, reentered_enter_raised
            if not reentered and record.msg.startswith("Returned parser"):
                reentered = True
                # Fail before a recursive lock acquisition could hang this test.
                lock = getattr(lease, "_lock", None)
                if lock is not None and lock.locked():
                    pytest.fail("Lease lock held during return logging")
                try:
                    lease.__enter__()
                except RuntimeError:
                    reentered_enter_raised = True
                lease.release()

    handler = ReentrantReleaseHandler()
    factory_logger.setLevel(logging.DEBUG)
    factory_logger.addHandler(handler)
    try:
        lease.release()
    finally:
        factory_logger.removeHandler(handler)
        factory_logger.setLevel(previous_level)

    assert reentered
    assert _idle(factory).count(parser) == 1
    _assert_single_live_ownership(factory, parser, expected_count=1)
    assert reentered_enter_raised
    lease.release()
    assert _idle(factory).count(parser) == 1
    with pytest.raises(RuntimeError, match="already been released"):
        lease.__enter__()


@pytest.mark.parametrize("discard_reason", ["cleared", "configured"])
def test_overlapping_release_discards_non_reusable_parser_once(discard_reason):
    factory = _factory()
    config = ParserConfig() if discard_reason == "configured" else None
    lease = factory.acquire_parser("python", config)
    parser = lease.__enter__()
    if discard_reason == "cleared":
        factory.clear_cache()

    release_calls = _overlap_release(factory, lease)

    assert release_calls == 1
    assert parser not in _idle(factory)
    _assert_single_live_ownership(factory, parser, expected_count=0)
    with pytest.raises(RuntimeError, match="already been released"):
        lease.__enter__()


def test_overlapping_release_preserves_cancelled_parse_reset():
    factory = _factory()
    long_source = b"first = 123456\n" * 800
    lease = factory.acquire_parser("python")
    parser = lease.__enter__()
    with pytest.raises(ValueError, match="Parsing failed"):
        parser.parse(
            lambda offset, point: long_source[offset : offset + 512],
            progress_callback=lambda offset, has_error: offset > 100,
        )

    release_calls = _overlap_release(factory, lease)

    assert _idle(factory).count(parser) == 1
    assert release_calls == 1
    source = b"def clean():\n    return 3\n"
    with factory.acquire_parser("python") as reused:
        assert reused is parser
        with factory.acquire_parser("python") as sibling:
            assert sibling is not reused
        root = reused.parse(source).root_node
        assert not root.has_error
        assert root.end_byte == len(source)
        assert [child.type for child in root.named_children] == ["function_definition"]


_DOT_INITIAL_SOURCE = b"n = 2\n"
_DOT_NEXT_SOURCE = b"def other():\n    return 99\n"
_DOT_AFTER_DISABLE_SOURCE = b"n = 3\n"
_DOT_CALLER_SENTINEL = b"# caller-handle-usable\n"


def _parse_clean(parser, source: bytes) -> None:
    tree = parser.parse(source)
    assert tree.root_node.text == source
    assert not tree.root_node.has_error


def _enable_dot_graphs(parser, trace_file) -> None:
    """Transfer a dedicated duplicate descriptor to the native parser."""
    parser.print_dot_graphs(os.dup(trace_file.fileno()))


def _read_trace(trace_file) -> bytes:
    trace_file.seek(0)
    return trace_file.read()


def _assert_trace_file_usable(trace_file, expected_prefix: bytes) -> None:
    assert _read_trace(trace_file) == expected_prefix
    trace_file.seek(0, os.SEEK_END)
    trace_file.write(_DOT_CALLER_SENTINEL)
    trace_file.flush()
    assert _read_trace(trace_file) == expected_prefix + _DOT_CALLER_SENTINEL


def _acquire_next_reused_parser(
    factory: ParserFactory,
    first,
    *,
    idle_path: str,
    trace_file,
    expected_before: bytes,
) -> tuple[object, object | None]:
    other = factory.acquire_parser("python") if idle_path == "pool" else None
    if other is not None:
        other_parser = other.__enter__()
        assert other_parser is not first
        _parse_clean(other_parser, b"a = 1\n")
        assert _read_trace(trace_file) == expected_before
    return factory.acquire_parser("python"), other


@pytest.mark.parametrize("idle_path", ["cache", "pool"])
@pytest.mark.parametrize("mode", ["clean", "enabled", "reset", "explicit-disable"])
def test_lease_disables_dot_graphs_before_reuse(idle_path, mode):
    factory = _factory()
    with tempfile.TemporaryFile("w+b") as trace_file:
        blocker = factory.acquire_parser("python") if idle_path == "pool" else None
        try:
            with factory.acquire_parser("python") as first:
                assert first.logger is None
                if mode != "clean":
                    _enable_dot_graphs(first, trace_file)
                _parse_clean(first, _DOT_INITIAL_SOURCE)
                if mode == "explicit-disable":
                    first.print_dot_graphs(None)
                elif mode == "reset":
                    first.reset()
                if blocker is not None:
                    blocker.release()
                    blocker = None
        finally:
            if blocker is not None:
                blocker.release()

        assert _idle(factory)[-1] is first
        after_first = _read_trace(trace_file)
        if mode == "clean":
            assert after_first == b""
        else:
            assert len(after_first) > 0
            assert b"digraph" in after_first
            assert after_first.count(b'label="new_parse"') == 1
            assert b"function_definition" not in after_first

        second_lease, other = _acquire_next_reused_parser(
            factory,
            first,
            idle_path=idle_path,
            trace_file=trace_file,
            expected_before=after_first,
        )
        try:
            with second_lease as second:
                assert second is first
                assert second.logger is None
                try:
                    _parse_clean(second, _DOT_NEXT_SOURCE)
                finally:
                    # Also confirms disabling an already-disabled trace is harmless
                    # and prevents descriptor leaks if cleanup is omitted.
                    second.print_dot_graphs(None)
                _parse_clean(second, _DOT_AFTER_DISABLE_SOURCE)
        finally:
            if other is not None:
                other.release()

        after_second = _read_trace(trace_file)
        assert len(after_second) == len(after_first)
        assert after_second == after_first
        assert b"function_definition" not in after_second
        if mode != "clean":
            assert after_second.count(b'label="new_parse"') == 1
        _assert_trace_file_usable(trace_file, after_first)


def test_parser_reset_alone_leaves_dot_graphs_active():
    """Negative control: parser.reset() alone does not disable DOT output."""
    factory = _factory()
    with tempfile.TemporaryFile("w+b") as trace_file:
        with factory.acquire_parser("python") as parser:
            _enable_dot_graphs(parser, trace_file)
            try:
                _parse_clean(parser, _DOT_INITIAL_SOURCE)
                parser.reset()
                _parse_clean(parser, _DOT_NEXT_SOURCE)
            finally:
                parser.print_dot_graphs(None)
        data = _read_trace(trace_file)
        assert b"digraph" in data
        assert data.count(b'label="new_parse"') == 2
        assert b"function_definition" in data
        _assert_trace_file_usable(trace_file, data)


def test_cancelled_parse_with_dot_graphs_resets_and_disables_before_reuse():
    factory = _factory()
    long_source = b"first = 123456\n" * 800
    with tempfile.TemporaryFile("w+b") as trace_file:
        with factory.acquire_parser("python") as first:
            _enable_dot_graphs(first, trace_file)
            with pytest.raises(ValueError, match="Parsing failed"):
                first.parse(
                    lambda offset, point: long_source[offset : offset + 512],
                    progress_callback=lambda offset, has_error: offset > 100,
                )
        after_first = _read_trace(trace_file)
        assert len(after_first) > 0
        assert b"digraph" in after_first
        assert b"function_definition" not in after_first

        with factory.acquire_parser("python") as second:
            assert second is first
            try:
                root = second.parse(_DOT_NEXT_SOURCE).root_node
                assert not root.has_error
                assert root.end_byte == len(_DOT_NEXT_SOURCE)
                assert [c.type for c in root.named_children] == ["function_definition"]
            finally:
                second.print_dot_graphs(None)
        after_second = _read_trace(trace_file)
        assert len(after_second) == len(after_first)
        assert after_second == after_first
        assert b"function_definition" not in after_second
        _assert_trace_file_usable(trace_file, after_first)


def test_exceptional_lease_disables_dot_graphs_before_reuse():
    factory = _factory()
    with tempfile.TemporaryFile("w+b") as trace_file:
        with pytest.raises(RuntimeError, match="lease boom"):
            with factory.acquire_parser("python") as first:
                _enable_dot_graphs(first, trace_file)
                _parse_clean(first, _DOT_INITIAL_SOURCE)
                raise RuntimeError("lease boom")

        after_first = _read_trace(trace_file)
        assert b"digraph" in after_first
        assert after_first.count(b'label="new_parse"') == 1
        assert b"function_definition" not in after_first

        with factory.acquire_parser("python") as second:
            assert second is first
            try:
                _parse_clean(second, _DOT_NEXT_SOURCE)
            finally:
                second.print_dot_graphs(None)

        assert _read_trace(trace_file) == after_first
        _assert_trace_file_usable(trace_file, after_first)


class _RecordingParser:
    """Call-order double for release-path DOT disable and reset checks."""

    def __init__(self, language: object, on_dot=None) -> None:
        self.language: object = language
        self.logger: object = None
        self.included_ranges = list(_WHOLE_DOCUMENT_RANGES)
        self.events: list[tuple[str, object]] = []
        self._on_dot = on_dot

    def print_dot_graphs(self, file: object) -> None:
        self.events.append(("dot", file))
        if self._on_dot is not None:
            self._on_dot(file)

    def reset(self) -> None:
        self.events.append(("reset", None))


class _RecordingFactory(ParserFactory):
    def __init__(self, *, pool_size: int = 5, on_dot=None) -> None:
        super().__init__(
            LanguageRegistry(
                Path(__file__).parent.parent / "build" / "my-languages.so"
            ),
            pool_size=pool_size,
        )
        self._on_dot = on_dot

    def _create_parser(self, language: str):
        self._parser_count += 1
        return _RecordingParser(
            self._registry.get_language(language),
            on_dot=self._on_dot,
        )


@pytest.mark.parametrize(
    "outcome",
    [
        "reusable",
        "configured",
        "cleared",
        "mutated-logger",
        "mutated-ranges",
        "mutated-language",
        "mutated-absent-language",
        "pool-full",
    ],
)
@pytest.mark.parametrize("exc_exit", [False, True])
def test_lease_return_disables_dot_across_outcomes(outcome, exc_exit):
    factory = _RecordingFactory(pool_size=1)
    config = (
        ParserConfig(included_ranges=[_SECOND_LINE])
        if outcome == "configured"
        else None
    )
    lease = factory.acquire_parser("python", config)
    captured = None

    def _run() -> None:
        nonlocal captured
        with lease as parser:
            captured = parser
            if outcome == "cleared":
                factory.clear_cache()
            elif outcome == "mutated-logger":
                parser.logger = lambda *args: None
            elif outcome == "mutated-ranges":
                parser.included_ranges = [_SECOND_LINE]
            elif outcome == "mutated-language":
                parser.language = object()
            elif outcome == "mutated-absent-language":
                parser.language = None
            elif outcome == "pool-full":
                fillers = [factory.acquire_parser("python") for _ in range(2)]
                for filler in fillers:
                    filler.release()
            if exc_exit:
                raise RuntimeError("lease failed")

    if exc_exit:
        with pytest.raises(RuntimeError, match="lease failed"):
            _run()
    else:
        _run()

    assert captured is not None
    # Repeated release must not disable DOT a second time.
    lease.release()

    if outcome == "reusable":
        assert captured.events == [("dot", None), ("reset", None)]
        assert captured in _idle(factory)
    elif outcome == "pool-full":
        assert captured.events == [("dot", None), ("reset", None)]
        assert captured not in _idle(factory)
    else:
        assert captured.events == [("dot", None)]
        assert captured not in _idle(factory)


@pytest.mark.parametrize("invalidate", [False, True])
def test_dot_disable_runs_once_after_detach_and_outside_factory_lock(invalidate):
    observations: list[tuple[bool, bool]] = []
    active_lease = None

    def on_dot(file: object) -> None:
        assert file is None
        assert active_lease is not None
        detached = False
        try:
            active_lease.__enter__()
        except RuntimeError:
            detached = True
        # Re-entrant release after detach must be a no-op.
        active_lease.release()

        lock_free = False

        def probe_lock() -> None:
            nonlocal lock_free
            if factory._lock.acquire(blocking=False):
                lock_free = True
                factory._lock.release()

        worker = Thread(target=probe_lock, daemon=True)
        worker.start()
        worker.join(timeout=_BOUNDED_WAIT_SECONDS)
        assert not worker.is_alive()
        observations.append((detached, lock_free))

    factory = _RecordingFactory(on_dot=on_dot)
    active_lease = factory.acquire_parser("python")
    parser = active_lease.__enter__()
    if invalidate:
        factory.clear_cache()

    release_calls = _overlap_release(factory, active_lease)

    assert release_calls == 1
    assert observations == [(True, True)]
    if invalidate:
        assert parser.events == [("dot", None)]
        assert parser not in _idle(factory)
    else:
        assert parser.events == [("dot", None), ("reset", None)]
        assert parser in _idle(factory)
