"""Tools primitive — tool system with ABC interface and built-in tools."""

from __future__ import annotations

from shield.tools._stubs import BaseTool, ToolExecutor, ToolSpec

# Import built-in tools to trigger @ToolRegistry.register() decorators.
# Each is wrapped in try/except so the package loads even before the
# individual tool modules are created.
try:
    import shield.tools.calculator  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.think  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.retrieval  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.llm_tool  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.file_read  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.web_search  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.weather  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.fx_macro  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.code_interpreter  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.code_interpreter_docker  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.repl  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.storage_tools  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.mcp_adapter  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.channel_tools  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.http_request  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.docker_shell_exec  # noqa: F401
    import shield.tools.shell_exec  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.memory_manage  # noqa: F401
except ImportError:
    pass
try:
    import shield.tools.user_profile_manage  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.skill_manage  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.file_write  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.apply_patch  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.git_tool  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.db_query  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.pdf_tool  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.image_tool  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.audio_tool  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.knowledge_tools  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.text_to_speech  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.digest_collect  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.scan_chunks  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.knowledge_sql  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.apple_calendar  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.personal_data  # noqa: F401
    import shield.tools.action_tools  # noqa: F401
    import shield.tools.memory_tools  # noqa: F401
    import shield.tools.note_tools  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.knowledge_search  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.browser  # noqa: F401
    import shield.tools.browser_axtree  # noqa: F401
except ImportError:
    pass

try:
    import shield.tools.proactive_tools  # noqa: F401
except ImportError:
    pass

__all__ = ["BaseTool", "ToolExecutor", "ToolSpec"]
