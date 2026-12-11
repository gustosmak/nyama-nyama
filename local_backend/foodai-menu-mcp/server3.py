"""Read-only standalone MCP frontend to the same catalog as FastAPI."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastmcp import FastMCP
from database.store import open_engine, migrate, get_menu_batch as read_batch

engine = open_engine()
mcp = FastMCP("FoodAI-Menu")


@mcp.tool()
def get_menu_batch(restaurant_ids: list[int]) -> dict:
    return read_batch(engine, restaurant_ids)


@mcp.tool()
def get_menu(restaurant_id: int) -> dict:
    return read_batch(engine, [restaurant_id]).get(
        restaurant_id, {"status": "not_found"}
    )


if __name__ == "__main__":
    migrate(engine)
    mcp.run(transport="streamable-http")
