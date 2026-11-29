"""Operators — persistent, scheduled autonomous agents."""

from shield.operators.loader import load_operator
from shield.operators.manager import OperatorManager
from shield.operators.types import OperatorManifest

__all__ = ["OperatorManifest", "OperatorManager", "load_operator"]
