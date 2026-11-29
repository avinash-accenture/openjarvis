"""Skill system — reusable multi-tool compositions."""

from shield.skills.dependency import (
    DependencyCycleError,
    DepthExceededError,
    build_dependency_graph,
    compute_capability_union,
    validate_dependencies,
)
from shield.skills.executor import SkillExecutor, SkillResult
from shield.skills.importer import ImportResult, SkillImporter
from shield.skills.loader import (
    discover_skills,
    load_skill,
    load_skill_directory,
    load_skill_markdown,
)
from shield.skills.manager import SkillManager
from shield.skills.parser import SkillParseError, SkillParser
from shield.skills.tool_adapter import SkillTool
from shield.skills.tool_translator import TOOL_TRANSLATION, ToolTranslator
from shield.skills.types import SkillManifest, SkillStep

__all__ = [
    "DependencyCycleError",
    "DepthExceededError",
    "ImportResult",
    "SkillExecutor",
    "SkillImporter",
    "SkillManager",
    "SkillManifest",
    "SkillParseError",
    "SkillParser",
    "SkillResult",
    "SkillStep",
    "SkillTool",
    "TOOL_TRANSLATION",
    "ToolTranslator",
    "build_dependency_graph",
    "compute_capability_union",
    "discover_skills",
    "load_skill",
    "load_skill_directory",
    "load_skill_markdown",
    "validate_dependencies",
]
