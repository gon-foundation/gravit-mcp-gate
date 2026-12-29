"""A small MCP server built with the official SDK. It knows nothing about the gate."""
from mcp.server import MCPServer

mcp = MCPServer("bank")


@mcp.tool()
def get_balance() -> str:
    return "5000.00 CHF"


@mcp.tool()
def publish_report(id: str) -> str:
    return f"published {id}"


if __name__ == "__main__":
    mcp.run()
