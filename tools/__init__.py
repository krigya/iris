"""Tool registry. Add a tool by decorating a function with @tool in any module
imported below - it automatically becomes available to Iris."""
import json
import traceback

_TOOLS: dict[str, dict] = {}


def tool(name: str, description: str, params: dict | None = None, required: list | None = None):
    def deco(fn):
        _TOOLS[name] = {
            "fn": fn,
            "schema": {
                "name": name,
                "description": description,
                "input_schema": {
                    "type": "object",
                    "properties": params or {},
                    "required": required or [],
                },
            },
        }
        return fn
    return deco


def get_schemas() -> list[dict]:
    return [t["schema"] for t in _TOOLS.values()]


def run_tool(name: str, args: dict) -> str:
    if name not in _TOOLS:
        return f"Error: unknown tool '{name}'"
    try:
        out = _TOOLS[name]["fn"](**args)
        return out if isinstance(out, str) else json.dumps(out, default=str)
    except Exception as e:
        traceback.print_exc()
        return f"Error running {name}: {e}"


# Import tool modules so their @tool decorators register.
from . import activity_tools, apps, basic, files, schedule, screen  # noqa: E402,F401
