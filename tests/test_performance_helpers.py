"""Regression tests for the memory pool, the monitor and the performance framework.

They cover the faults of Consiliency/treesitter-chunker#1039 in these modules.
"""

from __future__ import annotations

import functools
import gc
import tracemalloc
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest

from chunker.performance.core import performance_framework
from chunker.performance.core.performance_framework import (
    MetricsCollector,
    OptimizationEngine,
    PerformanceManager,
    PerformanceMetric,
    PerformanceProfile,
    PerformanceUtils,
)
from chunker.performance.optimization.memory_pool import MemoryPool
from chunker.performance.optimization.monitor import PerformanceMonitor

GIB = 1024**3


@pytest.fixture
def tracing() -> Iterator[None]:
    was_tracing = tracemalloc.is_tracing()
    tracemalloc.start()
    yield
    if not was_tracing:
        tracemalloc.stop()


@pytest.fixture
def stopped_tracing_afterwards() -> Iterator[None]:
    was_tracing = tracemalloc.is_tracing()
    yield
    if not was_tracing:
        tracemalloc.stop()


# MemoryPool


@pytest.mark.parametrize("resource_type", ["byte_buffer", "chunk_list"])
def test_pool_reuses_a_released_resource(resource_type: str) -> None:
    pool = MemoryPool()
    first = pool.acquire(resource_type)
    second = pool.acquire(resource_type)
    assert first is not second
    assert pool.get_stats()[resource_type]["in_use"] == 2

    pool.release(first)
    assert pool.size(resource_type) == 1
    assert pool.acquire(resource_type) is first
    assert pool.get_stats()[resource_type] == {
        "pooled": 0,
        "in_use": 2,
        "acquired": 3,
        "released": 1,
        "created": 2,
    }


def test_pool_returns_clean_resources() -> None:
    pool = MemoryPool()
    buffer = pool.acquire("byte_buffer")
    buffer[:] = b"x" * len(buffer)
    chunks = pool.acquire("chunk_list")
    chunks.append("old")
    pool.release(buffer)
    pool.release(chunks)

    assert not any(pool.acquire("byte_buffer"))
    assert pool.acquire("chunk_list") == []


def test_pool_does_not_hand_out_a_resource_twice_after_a_double_release() -> None:
    pool = MemoryPool()
    chunks = pool.acquire("chunk_list")
    pool.release(chunks)
    pool.release(chunks)

    assert pool.size("chunk_list") == 1
    assert pool.acquire("chunk_list") is not pool.acquire("chunk_list")


def test_pool_drops_a_buffer_with_another_size() -> None:
    pool = MemoryPool()
    buffer = pool.acquire("byte_buffer")
    size = len(buffer)
    buffer.extend(b"more")
    pool.release(buffer)

    assert pool.size("byte_buffer") == 0
    assert pool.get_stats()["byte_buffer"]["in_use"] == 0
    assert len(pool.acquire("byte_buffer")) == size


def test_pool_accepts_a_list_it_did_not_create() -> None:
    pool = MemoryPool(max_pool_size=1)
    pool.release([])
    pool.release([])
    assert pool.size("chunk_list") == 1


def test_pool_statistics_include_parsers() -> None:
    pool = MemoryPool()
    parser = pool.acquire_parser("python")
    pool.acquire_parser("python")
    pool.release_parser(parser, "python")

    assert pool.get_stats() == {
        "parser:python": {
            "pooled": 0,
            "in_use": 0,
            "acquired": 2,
            "released": 1,
            "created": 0,
        },
    }


# PerformanceMonitor


def test_monitor_does_not_grow_with_each_operation() -> None:
    monitor = PerformanceMonitor()
    for _ in range(3000):
        monitor.end_operation(monitor.start_operation("parse"))

    kept = sum(
        len(values)
        for store in vars(monitor).values()
        if isinstance(store, (dict, list))
        for values in (store.values() if isinstance(store, dict) else [store])
        if isinstance(values, list)
    )
    assert kept == 1000
    assert monitor.get_metrics()["operation.parse"]["count"] == 1000


# PerformanceManager


def _manager(
    monkeypatch: pytest.MonkeyPatch,
    cpu: dict[str, Any],
    memory: dict[str, Any],
) -> PerformanceManager:
    manager = PerformanceManager()
    collector = manager.metrics_collector
    monkeypatch.setattr(collector, "collect_cpu_metrics", lambda: cpu)
    monkeypatch.setattr(collector, "collect_memory_metrics", lambda: memory)
    monkeypatch.setattr(
        collector,
        "collect_io_metrics",
        lambda: {"disk_read_bytes": 5 * GIB, "disk_read_time": 9000},
    )
    return manager


IDLE_CPU = {
    "cpu_percent": 3.0,
    "cpu_core_0_percent": 3.0,
    "cpu_freq_current": 2400.0,
    "cpu_freq_max": 3200.0,
    "load_avg_1min": 95.0,
    "load_avg_5min": 95.0,
    "load_avg_15min": 95.0,
}
IDLE_MEMORY = {
    "memory_total": 64 * GIB,
    "memory_available": 60 * GIB,
    "memory_percent": 6.0,
    "swap_total": 8 * GIB,
    "swap_percent": 0.0,
}


@pytest.mark.usefixtures("stopped_tracing_afterwards")
def test_health_of_an_idle_machine_is_good(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _manager(monkeypatch, IDLE_CPU, IDLE_MEMORY)

    analysis = manager.analyze_performance()

    assert analysis["overall_health"] == "good"
    assert analysis["bottlenecks"] == []
    assert analysis["optimization_potential"] == 0.0
    assert manager.optimize_system()["optimizations_applied"] == []


@pytest.mark.usefixtures("stopped_tracing_afterwards")
@pytest.mark.parametrize(
    ("percent", "health"),
    [(95.0, "critical"), (80.0, "good")],
)
def test_health_still_follows_percentages(
    monkeypatch: pytest.MonkeyPatch, percent: float, health: str
) -> None:
    manager = _manager(
        monkeypatch, IDLE_CPU, {**IDLE_MEMORY, "memory_percent": percent}
    )
    analysis = manager.analyze_performance()
    assert analysis["overall_health"] == health
    assert "Memory pressure detected" in analysis["bottlenecks"]


@pytest.mark.usefixtures("stopped_tracing_afterwards")
def test_a_collection_error_does_not_drop_the_other_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = _manager(monkeypatch, {"cpu_collection_error": "no access"}, IDLE_MEMORY)
    profile = manager.collect_system_metrics()
    assert len(profile.get_metrics_by_category("memory")) == len(IDLE_MEMORY)
    assert profile.get_critical_metrics() == []
    # The validation framework compares the values as numbers.
    assert not any(isinstance(metric.value, str) for metric in profile.metrics)


@pytest.mark.usefixtures("stopped_tracing_afterwards")
@pytest.mark.parametrize(
    ("name", "unit"),
    [
        ("cpu_percent", "%"),
        ("process_memory_percent", "%"),
        ("cpu_freq_current", "MHz"),
        ("load_avg_1min", "load"),
        ("process_cpu_time", "s"),
        ("memory_total", "bytes"),
        ("swap_free", "bytes"),
        ("process_memory_rss", "bytes"),
        ("tracemalloc_peak", "bytes"),
        ("disk_read_bytes", "bytes"),
        ("disk_read_count", "count"),
        ("disk_write_time", "ms"),
        ("network_packets_sent", "count"),
        ("network_errin", "count"),
        ("network_dropout", "count"),
        ("process_block_input", "count"),
        ("process_voluntary_switches", "count"),
        ("memory_collection_error", "value"),
    ],
)
def test_metric_units(name: str, unit: str) -> None:
    assert MetricsCollector()._get_metric_unit(name) == unit


def test_only_percentages_count_as_sustained_cpu_usage() -> None:
    metrics = [
        PerformanceMetric(
            name=name,
            value=value,
            unit=unit,
            timestamp=datetime.now(),
            context={},
            category="cpu",
            severity="normal",
        )
        for name, value, unit in [
            ("cpu_percent", 5.0, "%"),
            ("cpu_freq_current", 2400.0, "MHz"),
            ("cpu_freq_min", 800.0, "MHz"),
            ("cpu_freq_max", 3200.0, "MHz"),
        ]
    ]
    profile = PerformanceProfile("system", metrics, 0.0, 0.0, [])
    assert OptimizationEngine().detect_bottlenecks(profile) == []


# OptimizationEngine


def test_memory_optimization_leaves_gc_debugging_alone() -> None:
    before = gc.get_debug()
    try:
        assert OptimizationEngine().apply_optimization(
            {"strategy": "memory_optimization"}
        )
        assert gc.get_debug() == before
    finally:
        gc.set_debug(before)


def test_validation_uses_the_newest_result() -> None:
    engine = OptimizationEngine()
    outcomes: list[bool | Exception] = [True, False, True, RuntimeError("broken")]
    expected = [True, False, True, False]

    def strategy(_optimization: dict[str, Any]) -> bool:
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    engine.register_optimization_strategy("custom", strategy)
    optimization = {"strategy": "custom"}
    assert not engine.validate_optimization(optimization)
    for result in expected:
        assert engine.apply_optimization(optimization) is result
        assert engine.validate_optimization(optimization) is result

    last = engine.get_optimization_history()[-1]
    assert (last["status"], last["error"]) == ("failed", "broken")


def test_history_keeps_an_optimization_that_the_caller_changes() -> None:
    engine = OptimizationEngine()
    outcomes = [True, False, True]
    for name in ("a", "b"):
        engine.register_optimization_strategy(name, lambda _: outcomes.pop(0))

    engine.apply_optimization({"strategy": "a"})
    reused = {"strategy": "a"}
    engine.apply_optimization(reused)
    reused["strategy"] = "b"
    engine.apply_optimization(reused)

    assert not engine.validate_optimization({"strategy": "a"})
    assert engine.validate_optimization({"strategy": "b"})


# PerformanceUtils


@pytest.mark.usefixtures("tracing")
@pytest.mark.parametrize("time_outside", [True, False])
def test_statistics_of_both_decorators(time_outside: bool) -> None:
    decorators = [
        PerformanceUtils.profile_memory_usage,
        PerformanceUtils.measure_execution_time,
    ]
    if not time_outside:
        decorators.reverse()

    def work() -> int:
        return 1

    function: Any = work
    for decorate in decorators:
        function = decorate(function)
    for _ in range(3):
        assert function() == 1

    stats = PerformanceUtils.get_function_performance_stats(function)
    assert stats["timing_stats"]["count"] == 3
    assert stats["memory_stats"]["count"] == 3

    PerformanceUtils.clear_function_performance_data(function)
    stats = PerformanceUtils.get_function_performance_stats(function)
    assert stats["timing_stats"] == {}
    assert stats["memory_stats"] == {}


def test_statistics_are_found_behind_another_decorator() -> None:
    @functools.cache
    @PerformanceUtils.measure_execution_time
    def work() -> int:
        return 1

    work()
    stats = PerformanceUtils.get_function_performance_stats(work)
    assert stats["timing_stats"]["count"] == 1


def test_decorating_a_measured_function_again_counts_each_call_once() -> None:
    inner = PerformanceUtils.measure_execution_time(lambda: 1)
    inner()
    outer = PerformanceUtils.measure_execution_time(inner)
    outer()

    def count(function: Any) -> int:
        stats = PerformanceUtils.get_function_performance_stats(function)
        return int(stats["timing_stats"]["count"])

    assert (count(outer), count(inner)) == (1, 2)


def test_only_the_last_100_timings_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 0.0

    def work(seconds: float) -> None:
        nonlocal now
        now += seconds

    function = PerformanceUtils.measure_execution_time(work)
    monkeypatch.setattr(performance_framework.time, "perf_counter", lambda: now)
    for call in range(130):
        function(float(call))

    timing = PerformanceUtils.get_function_performance_stats(function)["timing_stats"]
    assert (timing["count"], timing["min_ms"], timing["max_ms"]) == (
        100,
        30_000.0,
        129_000.0,
    )


@pytest.mark.usefixtures("tracing")
def test_only_the_last_100_memory_measurements_are_kept() -> None:
    kept: list[bytes] = []

    def work(size: int) -> None:
        kept.append(bytes(size))

    function = PerformanceUtils.profile_memory_usage(work)
    function(5_000_000)
    for _ in range(100):
        function(1)

    memory = PerformanceUtils.get_function_performance_stats(function)["memory_stats"]
    assert memory["count"] == 100
    assert memory["max_bytes"] < 1_000_000
