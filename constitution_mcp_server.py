from urllib.parse import unquote

from mcp.server.fastmcp import FastMCP

from constitution_utils import (
    get_available_constitutions,
    get_combined_constitution_content,
    get_constitution_content,
)

app = FastMCP("Constitution Server")


def _normalize_mcp_id(raw_id: str) -> str:
    return unquote(raw_id).replace("__", "/").strip()


@app.resource("constitutions://list")
def list_constitutions() -> str:
    """List all available constitutions."""
    constitutions = get_available_constitutions()
    return "\n".join(f"- {k}: {v}" for k, v in constitutions.items())


@app.resource("constitutions://{constitution_id}")
def get_constitution(constitution_id: str) -> str:
    """Get a specific constitution by relative path (supports URL-encoded or '__' slash aliases)."""
    normalized = _normalize_mcp_id(constitution_id)
    content = get_constitution_content(normalized)
    if content is None:
        raise ValueError(f"Constitution {constitution_id} not found")
    return content


@app.resource("constitutions://combine/{constitution_ids}")
def combine_constitutions(constitution_ids: str) -> str:
    """Combine multiple constitutions (IDs separated by '+')."""
    ids = [_normalize_mcp_id(part) for part in constitution_ids.split("+") if part.strip()]
    content, loaded_ids = get_combined_constitution_content(ids)
    if not loaded_ids:
        raise ValueError("No valid constitutions found")
    return f"Combined constitutions ({', '.join(loaded_ids)}):\n\n{content}"


@app.tool()
def list_available_constitutions() -> dict[str, str]:
    """Return a dictionary of all available constitution relative paths and titles."""
    return get_available_constitutions()


@app.tool()
def read_constitution(relative_path: str) -> str:
    """Read a constitution's Markdown content by relative path (e.g. 'MoralTheory/stoic.md')."""
    content = get_constitution_content(relative_path)
    if content is None:
        raise ValueError(f"Constitution '{relative_path}' not found")
    return content


@app.tool()
def combine_multiple_constitutions(relative_paths: list[str]) -> str:
    """Combine multiple constitutions by relative path."""
    content, loaded_ids = get_combined_constitution_content(relative_paths)
    if not loaded_ids:
        raise ValueError("No valid constitutions found")
    return f"Combined constitutions ({', '.join(loaded_ids)}):\n\n{content}"


if __name__ == "__main__":
    app.run()
