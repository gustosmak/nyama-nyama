import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastmcp import FastMCP
from agents.validator import validated
from database.store import open_engine, migrate

mcp = FastMCP("FoodAI-Validator")
engine = open_engine()


@mcp.tool()
def validate_recommendation(set: dict, user_budget: int) -> dict:
    if user_budget <= 0 or type(set.get("restaurant_id")) is not int:
        return {"is_valid": False, "reason": "invalid_input"}
    rows = validated(engine, {user_budget: [set]})[user_budget]
    return (
        {"is_valid": True, "set": rows[0]}
        if rows
        else {"is_valid": False, "reason": "invalid_set"}
    )


if __name__ == "__main__":
    migrate(engine)
    mcp.run(transport="streamable-http")
