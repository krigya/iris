"""File index: knows what files exist in chosen folders and what's inside them.

Folders are listed in index_folders.txt (created on first run).
Stored in memory/files.db using SQLite full-text search. Re-scans every 10 minutes,
only re-reading files that changed. OneDrive files that aren't downloaded are indexed
by name only, so nothing gets downloaded behind your back.
"""
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime

import config

DB_PATH = config.MEMORY_DIR / "files.db"
FOLDERS_FILE = config.ROOT / "index_folders.txt"
RESCAN_SECONDS = 600
MAX_CHARS = 20000          # text stored per file
MAX_FILE_MB = 25
PDF_MAX_PAGES = 30

TEXT_EXT = {".txt", ".md", ".py", ".ipynb", ".tex", ".csv", ".json", ".js", ".ts", ".jsx",
            ".tsx", ".html", ".css", ".c", ".cpp", ".h", ".java", ".m", ".r", ".sql", ".yaml", ".yml"}
DOC_EXT = {".pdf", ".docx", ".pptx"}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".ipynb_checkpoints",
             "AppData", "$RECYCLE.BIN", "site-packages", "voices"}

DEFAULT_FOLDERS = """# Folders Iris indexes - one per line. %OneDrive% and ~ are expanded.
# Lines starting with ! are NEVER indexed (and everything inside them).
%OneDrive%\\Desktop
%OneDrive%\\Documents
~\\Downloads
C:\\dev
# !%OneDrive%\\Desktop\\Private
"""

_lock = threading.Lock()


# ---------- setup ----------
def _connect():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime REAL)")
    con.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
                   path UNINDEXED, name, folder, content, modified UNINDEXED,
                   tokenize='unicode61')""")
    return con


def _expand(p: str) -> str:
    return os.path.normcase(os.path.abspath(os.path.expandvars(os.path.expanduser(p.strip()))))


def load_folders():
    if not FOLDERS_FILE.exists():
        FOLDERS_FILE.write_text(DEFAULT_FOLDERS, encoding="utf-8")
    include, exclude = [], []
    for line in FOLDERS_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            exclude.append(_expand(line[1:]))
        else:
            path = _expand(line)
            if os.path.isdir(path) and "%" not in path:
                include.append(path)
    return include, exclude


def _excluded(path: str, exclude) -> bool:
    p = os.path.normcase(path)
    return any(p == e or p.startswith(e + os.sep) for e in exclude)


def _cloud_only(st) -> bool:
    """OneDrive placeholder that isn't downloaded - reading it would trigger a download."""
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & (0x00400000 | 0x00040000 | 0x00001000))  # RECALL_ON_DATA_ACCESS | RECALL_ON_OPEN | OFFLINE


# ---------- text extraction ----------
def extract_text(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            pages = PdfReader(path).pages[:PDF_MAX_PAGES]
            text = "\n".join((p.extract_text() or "") for p in pages)
        elif ext == ".docx":
            import docx
            text = "\n".join(p.text for p in docx.Document(path).paragraphs)
        elif ext == ".pptx":
            from pptx import Presentation
            text = "\n".join(sh.text for slide in Presentation(path).slides
                             for sh in slide.shapes if getattr(sh, "has_text_frame", False))
        elif ext == ".ipynb":
            nb = json.loads(open(path, encoding="utf-8", errors="ignore").read())
            text = "\n".join("".join(c.get("source", "")) for c in nb.get("cells", []))
        elif ext in TEXT_EXT:
            with open(path, encoding="utf-8", errors="ignore") as f:
                text = f.read(MAX_CHARS)
        else:
            return ""
    except Exception:
        return ""
    return re.sub(r"\s+", " ", text)[:MAX_CHARS]


# ---------- indexing ----------
def update_index() -> dict:
    include, exclude = load_folders()
    with _lock:
        con = _connect()
        known = dict(con.execute("SELECT path, mtime FROM files"))
        seen, changed = set(), 0

        for root in include:
            for dirpath, dirnames, filenames in os.walk(root):
                if _excluded(dirpath, exclude):
                    dirnames[:] = []
                    continue
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
                for fn in filenames:
                    if fn.startswith(("~$", ".")) or fn.endswith((".tmp", ".lnk")):
                        continue
                    path = os.path.join(dirpath, fn)
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    seen.add(path)
                    if known.get(path) == st.st_mtime:
                        continue

                    ext = os.path.splitext(fn)[1].lower()
                    readable = (ext in TEXT_EXT | DOC_EXT and not _cloud_only(st)
                                and st.st_size < MAX_FILE_MB * 1e6)
                    content = extract_text(path) if readable else ""
                    modified = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")

                    con.execute("DELETE FROM files_fts WHERE path = ?", (path,))
                    con.execute("INSERT INTO files_fts VALUES (?,?,?,?,?)",
                                (path, fn, os.path.basename(dirpath) + " " + dirpath, content, modified))
                    con.execute("INSERT OR REPLACE INTO files VALUES (?,?)", (path, st.st_mtime))
                    changed += 1
                    if changed % 200 == 0:
                        con.commit()

        removed = [p for p in known if p not in seen]
        for p in removed:
            con.execute("DELETE FROM files_fts WHERE path = ?", (p,))
            con.execute("DELETE FROM files WHERE path = ?", (p,))
        con.commit()
        total = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        con.close()
    return {"total": total, "changed": changed, "removed": len(removed), "folders": include}


def start_background_indexer():
    def loop():
        while True:
            try:
                stats = update_index()
                if stats["changed"] or stats["removed"]:
                    print(f"[files] indexed {stats['total']} files ({stats['changed']} updated)")
            except Exception as e:
                print(f"[files] indexing error: {e}")
            time.sleep(RESCAN_SECONDS)
    threading.Thread(target=loop, daemon=True).start()


# ---------- searching ----------
def _fts_query(text: str, mode: str) -> str:
    words = re.findall(r"\w+", text.lower())
    stop = {"the", "a", "an", "my", "of", "for", "file", "files", "where", "is", "find", "me", "and", "to", "in"}
    words = [w for w in words if w not in stop] or words
    return f" {mode} ".join(f'"{w}"*' for w in words)


def search(query: str, limit: int = 5) -> list[dict]:
    con = _connect()
    rows = []
    for mode in ("AND", "OR"):                 # strict first, then loose
        q = _fts_query(query, mode)
        if not q:
            break
        rows = con.execute(
            """SELECT path, name, modified,
                      snippet(files_fts, 3, '', '', '...', 12)
               FROM files_fts WHERE files_fts MATCH ?
               ORDER BY bm25(files_fts, 0, 10.0, 3.0, 1.0), modified DESC LIMIT ?""",
            (q, limit)).fetchall()
        if rows:
            break
    con.close()
    return [{"name": n, "path": p, "modified": m, "preview": s} for p, n, m, s in rows]


def is_indexed(path: str) -> bool:
    con = _connect()
    hit = con.execute("SELECT 1 FROM files WHERE path = ?", (path,)).fetchone()
    con.close()
    return bool(hit)


def stored_text(path: str) -> str:
    con = _connect()
    row = con.execute("SELECT content FROM files_fts WHERE path = ?", (path,)).fetchone()
    con.close()
    return row[0] if row else ""


if __name__ == "__main__":
    print("Indexing... (first run can take a few minutes)")
    print(update_index())
