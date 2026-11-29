"""Skill source resolvers — Hermes, OpenClaw, generic GitHub."""

from shield.skills.sources.base import ResolvedSkill, SourceResolver
from shield.skills.sources.github import GitHubResolver
from shield.skills.sources.hermes import HERMES_REPO_URL, HermesResolver
from shield.skills.sources.openclaw import OPENCLAW_REPO_URL, OpenClawResolver

__all__ = [
    "GitHubResolver",
    "HERMES_REPO_URL",
    "HermesResolver",
    "OPENCLAW_REPO_URL",
    "OpenClawResolver",
    "ResolvedSkill",
    "SourceResolver",
]
