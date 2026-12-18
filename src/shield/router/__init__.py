"""Phase 1 router: the taxonomy of requests, a side-effect-free classifier,
and a local trace of how each request was handled."""

from shield.router.classify import Route, classify
from shield.router.taxonomy import INTENTS, Intent

__all__ = ["INTENTS", "Intent", "Route", "classify"]
