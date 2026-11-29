"""MCP (Model Context Protocol) layer for SHIELD."""

from shield.mcp.client import MCPClient
from shield.mcp.protocol import MCPError, MCPNotification, MCPRequest, MCPResponse
from shield.mcp.server import MCPServer
from shield.mcp.transport import (
    InProcessTransport,
    MCPTransport,
    SSETransport,
    StdioTransport,
    StreamableHTTPTransport,
)

__all__ = [
    "MCPClient",
    "MCPError",
    "MCPNotification",
    "MCPRequest",
    "MCPResponse",
    "MCPServer",
    "MCPTransport",
    "InProcessTransport",
    "SSETransport",
    "StdioTransport",
    "StreamableHTTPTransport",
]
