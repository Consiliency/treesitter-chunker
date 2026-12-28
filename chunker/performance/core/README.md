# Performance Core Framework

This module provides the foundational infrastructure for all performance optimization components in Phase 3 of the treesitter-chunker project.

## Overview

The performance core framework offers comprehensive performance monitoring, analysis, and optimization capabilities for the treesitter-chunker system. It provides real-time metrics collection, bottleneck detection, optimization strategies, and budget management.

## Key Features

### 1. Performance Metrics Collection
- **Real-time metrics**: CPU, memory, I/O, and network performance tracking
- **Cross-platform support**: Works with or without psutil for maximum compatibility
- **Historical data**: Keep recent values of each metric
- **Contextual metadata**: Rich context information for each metric

### 2. Performance Analysis & Optimization
- **Bottleneck detection**: Automatically identify performance issues
- **Optimization strategies**: Built-in and extensible optimization algorithms
- **Validation**: `PerformanceManager.validate_optimizations()` compares the last two profiles from continuous monitoring; `OptimizationEngine.validate_optimization()` only checks whether the newest attempt of the strategy in the last ten recorded optimizations reported success

### 3. Budget Management
- **Performance budgets**: Set limits for key performance metrics
- **Violation detection**: Check each value with `check_budget_violation(metric, value)`; `PerformanceManager` does not check budgets itself
- **Alerting**: A violation is recorded and logged as a warning
- **Reporting**: Comprehensive budget utilization reports

### 4. Developer Utilities
- **Performance decorators**: Easy function timing and memory profiling
- **Benchmarking tools**: Statistical function performance analysis
- **Context managers**: Measure code block performance
- **Memory optimization**: Tools for efficient memory allocation

## Core Classes

### PerformanceMetric
Represents a single performance measurement with comprehensive metadata:
- Value, unit, timestamp, category, severity
- Contextual information and custom metadata
- Serialization support for persistence

### PerformanceProfile
Complete performance snapshot for a system component:
- Collection of related metrics
- Optimization recommendations
- Field for baseline comparison data, which the framework does not fill
- Profile timing information

### PerformanceManager
Central orchestration and management:
- System-wide metrics collection
- Performance analysis and bottleneck detection
- Optimization application and validation
- Continuous monitoring capabilities

### MetricsCollector
Real-time performance data collection:
- CPU, memory, I/O metrics
- Configurable collection intervals
- Historical data storage
- Thread-safe operations

### OptimizationEngine
Core optimization algorithms and strategies:
- Built-in optimization strategies (GC, memory, CPU affinity, thread stack size)
- Extensible strategy registration
- History of applied optimizations and whether they succeeded

### PerformanceBudget
Budget management:
- Configurable performance limits
- Violation detection for the values you pass in
- Utilization reporting
- Budget health monitoring

### PerformanceUtils
Common utilities and helpers:
- Execution timing decorators
- Memory profiling decorators
- Function benchmarking
- Memory allocation optimization

## Usage Examples

### Basic System Monitoring
```python
from chunker.performance.core import PerformanceManager

# Create manager
manager = PerformanceManager()

# Collect system metrics
profile = manager.collect_system_metrics()
print(f"Collected {len(profile.metrics)} metrics")
print(f"Optimization potential: {profile.optimization_potential}%")
```

### Performance Analysis and Optimization
```python
# Analyze performance
analysis = manager.analyze_performance()
print(f"System health: {analysis['overall_health']}")

# Apply optimizations if needed
if analysis['overall_health'] != 'good':
    result = manager.optimize_system()
    print(f"Applied {len(result['optimizations_applied'])} optimizations")
```

`overall_health` depends only on percentages, such as `cpu_percent`, `cpu_core_0_percent` and `memory_percent`: one value above 90% makes it `critical`, also that of a single CPU core, and more than two values above 70% make it `warning`. Sizes, frequencies, load averages and counts are reported, but not rated.

`optimize_system()` applies no optimizations when health is `good`. Otherwise it may raise garbage collection thresholds, limit the process to CPU cores 0-3 or set the thread stack size to 512 KB. It does not undo these changes.

### Budget Management
```python
from chunker.performance.core import PerformanceBudget

# Set performance budgets
budget = PerformanceBudget()
budget.set_budget_limit('cpu_percent', 80.0)
budget.set_budget_limit('memory_percent', 85.0)

# Check for violations
violation = budget.check_budget_violation('cpu_percent', 90.0)
if violation:
    print("CPU budget exceeded!")
```

### Function Performance Monitoring
```python
from chunker.performance.core import PerformanceUtils

@PerformanceUtils.measure_execution_time
def expensive_function():
    return sum(range(100_000))

expensive_function()

# Get performance statistics
stats = PerformanceUtils.get_function_performance_stats(expensive_function)
print(f"Average execution time: {stats['timing_stats']['avg_ms']:.2f}ms")
```

`PerformanceUtils.profile_memory_usage` works the same way and fills `memory_stats`, but only while `tracemalloc` is running (`tracemalloc.start()`). You can use both on one function. Put `profile_memory_usage` first (outermost): its memory snapshots take time, which `measure_execution_time` would otherwise include.

### Continuous Monitoring
```python
import time

from chunker.performance.core import PerformanceManager

# Start continuous monitoring
manager = PerformanceManager(enable_continuous_monitoring=True)

# Let it run...
time.sleep(60)

# Get performance history
history = manager.get_performance_history()
print(f"Collected {len(history)} performance profiles")

# Stop monitoring
manager.stop_monitoring()
```

### Function Benchmarking
```python
def my_function(n):
    return sum(range(n))

# Benchmark with statistical analysis
results = PerformanceUtils.benchmark_function(my_function, iterations=1000, n=10000)
print(f"Average: {results['timing']['avg_ms']:.3f}ms")
print(f"Min: {results['timing']['min_ms']:.3f}ms")
print(f"Max: {results['timing']['max_ms']:.3f}ms")
```

## Advanced Features

### Custom Optimization Strategies
```python
from chunker.performance.core import OptimizationEngine

def custom_optimization(optimization_config):
    # Your optimization logic
    return True  # False if it failed

# Register custom strategy
engine = OptimizationEngine()
engine.register_optimization_strategy('my_optimization', custom_optimization)

# Custom strategies are never selected automatically: apply them yourself
engine.apply_optimization({'strategy': 'my_optimization'})
```

### Budget Configuration Export/Import
```python
# Export budget configuration
config = budget.export_budget_config()

# Import to another system
new_budget = PerformanceBudget()
new_budget.import_budget_config(config)
```

### Performance Context Managers
```python
# Measure code block performance (the result is only logged, at DEBUG level)
context = PerformanceUtils.create_performance_context_manager("data_processing")
with context:
    # Your code here
    process_large_dataset()
```

## Configuration

### Default Budget Limits
- CPU usage: 80%
- Memory usage: 85%
- Swap usage: 50%
- Load average (1 min): 2.0
- Response time: 1000ms
- Memory growth rate: 100MB/min

### Collection Intervals
- Default metrics collection: 1.0 second
- Continuous monitoring: 10.0 seconds (fixed)
- History retention: 1000 values per metric in `MetricsCollector`

## Dependencies

### Required
- Python 3.14+
- Standard library modules: `time`, `threading`, `gc`, `tracemalloc`; `resource` where it exists (not on Windows)

### Installed with the package
- `psutil`: System metrics collection. The framework falls back to basic process metrics if it cannot be imported

## Thread Safety

- `PerformanceManager`, `MetricsCollector` and `PerformanceBudget` guard their shared data with locks
- `OptimizationEngine` and the statistics of the `PerformanceUtils` decorators are not locked
- Daemon threads for background operations
- Graceful shutdown handling

## Error Handling

The framework implements comprehensive error handling:
- Graceful degradation when psutil is unavailable
- Platform-specific feature detection
- Robust exception handling in monitoring loops
- Detailed logging for debugging

## Performance Considerations

- Creating a `PerformanceManager` or `MetricsCollector` starts `tracemalloc` for the whole process, which slows down memory allocation; call `tracemalloc.stop()` when you no longer need it
- Continuous monitoring is optional and always uses a 10-second interval; `MetricsCollector.start_collection(interval)` takes its own
- The profiles of continuous monitoring are kept without a limit: call `clear_performance_history()` in long-running processes

## Testing

The tests are in `tests/test_performance_framework.py` and `tests/test_performance_helpers.py`:
- Unit tests for all classes
- Integration tests for end-to-end workflows
- Mock-based testing for system dependencies

## Example Demo

See `examples/performance_framework_demo.py` for a demonstration of metrics collection, analysis, budgets, decorators, benchmarking and continuous monitoring.
