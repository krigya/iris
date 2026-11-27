"""File tools: find, open, and read Agastya's files (only ones in the index)."""
import os

from memory import file_index
from . import tool


@tool(
    "find_files",
    "Search Agastya's files by name, folder and contents. Use for any question about where a file is "
    "or which file contains something. Pass short keywords (e.g. 'PHAS0007 practical report').",
    {
        "query": {"type": "string", "description": "Keywords to search for."},
        "limit": {"type": "integer", "description": "Max results (default 5)."},
    },
    ["query"],
)
def find_files(query: str, limit: int = 5):
    results = file_index.search(query, limit)
    return results if results else "No matching files found."


@tool(
    "open_file",
    "Open a file or folder on Agastya's PC with its default app. Use the exact path from find_files.",
    {"path": {"type": "string", "description": "Exact path from find_files results."}},
    ["path"],
)
def open_file(path: str):
    if not file_index.is_indexed(path) and not os.path.isdir(path):
        return "Refused: that path isn't in the file index. Use find_files first."
    if not os.path.exists(path):
        return "That file no longer exists."
    os.startfile(path)
    return f"Opened {os.path.basename(path)}."


@tool(
    "read_file",
    "Read the text content of one of Agastya's files, to answer questions about what's in it. "
    "Use the exact path from find_files.",
    {
        "path": {"type": "string", "description": "Exact path from find_files results."},
        "max_chars": {"type": "integer", "description": "How much to read (default 4000)."},
    },
    ["path"],
)
def read_file(path: str, max_chars: int = 4000):
    if not file_index.is_indexed(path):
        return "Refused: that path isn't in the file index. Use find_files first."
    text = file_index.stored_text(path)
    if not text:
        return "No readable text (it may be an image, a cloud-only OneDrive file, or an unsupported type)."
    return text[:max_chars]


@tool("reindex_files", "Rescan Agastya's folders right now (use if he says he just added or moved files).")
def reindex_files():
    stats = file_index.update_index()
    return f"Index has {stats['total']} files; {stats['changed']} updated, {stats['removed']} removed."
