"""Top-level system composition: ShieldSystem, SystemBuilder, and helpers."""

from shield.system.builder import SystemBuilder
from shield.system.bundles import (
    AgentRuntime,
    Observability,
    Scheduling,
    SecurityContext,
)
from shield.system.core import ShieldSystem
from shield.system.orchestrator import QueryOrchestrator
from shield.system.protocols import OrchestratorDeps

__all__ = [
    "AgentRuntime",
    "ShieldSystem",
    "Observability",
    "OrchestratorDeps",
    "QueryOrchestrator",
    "Scheduling",
    "SecurityContext",
    "SystemBuilder",
]
