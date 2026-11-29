"""Optimization framework for SHIELD configuration tuning."""

from shield.learning.optimize.config import (
    load_benchmark_specs,
    load_objectives,
    load_optimize_config,
)
from shield.learning.optimize.llm_optimizer import LLMOptimizer
from shield.learning.optimize.optimizer import (
    OptimizationEngine,
    compute_pareto_frontier,
)
from shield.learning.optimize.search_space import (
    DEFAULT_SEARCH_SPACE,
    build_search_space,
)
from shield.learning.optimize.store import OptimizationStore
from shield.learning.optimize.trial_runner import (
    BenchmarkSpec,
    MultiBenchTrialRunner,
    TrialRunner,
)
from shield.learning.optimize.types import (
    ALL_OBJECTIVES,
    DEFAULT_OBJECTIVES,
    BenchmarkScore,
    ObjectiveSpec,
    OptimizationRun,
    SampleScore,
    SearchDimension,
    SearchSpace,
    TrialConfig,
    TrialFeedback,
    TrialResult,
)

__all__ = [
    "ALL_OBJECTIVES",
    "BenchmarkScore",
    "BenchmarkSpec",
    "DEFAULT_OBJECTIVES",
    "DEFAULT_SEARCH_SPACE",
    "LLMOptimizer",
    "MultiBenchTrialRunner",
    "ObjectiveSpec",
    "OptimizationEngine",
    "OptimizationRun",
    "OptimizationStore",
    "SampleScore",
    "SearchDimension",
    "SearchSpace",
    "TrialConfig",
    "TrialFeedback",
    "TrialResult",
    "TrialRunner",
    "build_search_space",
    "compute_pareto_frontier",
    "load_benchmark_specs",
    "load_objectives",
    "load_optimize_config",
]
