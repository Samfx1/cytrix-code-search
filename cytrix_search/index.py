"""Indexing: walk repos/directories, build a trigram index in SQLite.

The index stores, per file: repo, relative path, language, size, mtime, a
content hash, line count and the full text content (so search is self-contained
and does not depend on the source tree still being present). A separate trigram
table maps every distinct lowercased 3-gram to the files that contain it, which
lets the searcher narrow millions of lines to a handful of candidate files
before running the real match. This is the technique behind Google Code Search
and Hound (Russ Cox's trigram-index method).
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import time
from concurrent.futures import ProcessPoolExecutor

DEFAULT_DB = "data/cytrix-search.db"
MAX_BYTES = 1_500_000          # skip files larger than this (likely not source)
BINARY_SNIFF = 8192

# Directories never worth indexing.
DEFAULT_IGNORE_DIRS = {
    ".git", ".hg", ".svn", ".bzr", "node_modules", "__pycache__", ".venv",
    "venv", "env", "dist", "build", ".next", ".nuxt", "vendor", ".idea",
    ".vscode", "target", ".gradle", ".cache", "coverage", ".pytest_cache",
    ".mypy_cache", "bower_components", ".terraform",
}

# Extension -> language label (for filtering/facets).
LANG = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript",
    ".tsx": "TypeScript", ".go": "Go", ".rs": "Rust", ".java": "Java",
    ".kt": "Kotlin", ".c": "C", ".h": "C", ".cpp": "C++", ".cc": "C++",
    ".hpp": "C++", ".cs": "C#", ".rb": "Ruby", ".php": "PHP", ".swift": "Swift",
    ".m": "Objective-C", ".scala": "Scala", ".sh": "Shell", ".bash": "Shell",
    ".zsh": "Shell", ".ps1": "PowerShell", ".sql": "SQL", ".html": "HTML",
    ".htm": "HTML", ".css": "CSS", ".scss": "SCSS", ".sass": "Sass",
    ".vue": "Vue", ".svelte": "Svelte", ".json": "JSON", ".yaml": "YAML",
    ".yml": "YAML", ".toml": "TOML", ".ini": "INI", ".xml": "XML",
    ".md": "Markdown", ".rst": "reStructuredText", ".tf": "Terraform",
    ".dockerfile": "Dockerfile", ".make": "Makefile", ".pl": "Perl",
    ".lua": "Lua", ".r": "R", ".dart": "Dart", ".ex": "Elixir",
    ".exs": "Elixir", ".clj": "Clojure", ".hs": "Haskell", ".proto": "Protobuf",
}


def trigrams(text: str) -> set:
    """Return the set of distinct lowercased 3-grams in text."""
    t = text.lower()
    if len(t) < 3:
        return set()
    return {t[i:i + 3] for i in range(len(t) - 2)}


def detect_lang(path: str) -> str:
    base = os.path.basename(path).lower()
    if base in ("makefile", "dockerfile", "jenkinsfile", "gnumakefile"):
        return base.capitalize()
    return LANG.get(os.path.splitext(path)[1].lower(), "")


def _read_file(abspath: str):
    """Read a file, returning decoded text or None if binary/too big/unreadable."""
    try:
        with open(abspath, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError:
        return None, None
    if len(raw) > MAX_BYTES:
        return None, None
    if b"\x00" in raw[:BINARY_SNIFF]:
        return None, None
    for enc in ("utf-8", "latin-1"):
        try:
            return raw.decode(enc), raw
        except UnicodeDecodeError:
            continue
    return None, None


def _process_file(task):
    """Worker: turn (abspath, repo, relpath) into an index record."""
    abspath, repo, relpath = task
    content, raw = _read_file(abspath)
    if content is None:
        return None
    try:
        mtime = os.path.getmtime(abspath)
    except OSError:
        mtime = time.time()
    return {
        "repo": repo,
        "path": relpath,
        "abspath": abspath,
        "lang": detect_lang(relpath),
        "size": len(raw),
        "mtime": mtime,
        "sha": hashlib.sha1(raw).hexdigest(),
        "nlines": content.count("\n") + 1,
        "content": content,
        "tris": sorted(trigrams(content)),
    }


class Index:
    def __init__(self, db_path: str = DEFAULT_DB):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._schema()

    def _schema(self):
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS files(
            id INTEGER PRIMARY KEY,
            repo TEXT NOT NULL, path TEXT NOT NULL, abspath TEXT,
            lang TEXT, size INTEGER, mtime REAL, sha TEXT, nlines INTEGER,
            content TEXT,
            UNIQUE(repo, path)
        );
        CREATE TABLE IF NOT EXISTS trigrams(tri TEXT NOT NULL, file_id INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_tri ON trigrams(tri);
        CREATE INDEX IF NOT EXISTS idx_tri_file ON trigrams(file_id);
        CREATE INDEX IF NOT EXISTS idx_files_repo ON files(repo);
        CREATE INDEX IF NOT EXISTS idx_files_lang ON files(lang);
        """)
        self.conn.commit()

    def close(self):
        self.conn.close()

    # -- indexing -----------------------------------------------------------
    def _gather(self, root: str, repo: str, ignore_dirs: set):
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in ignore_dirs]
            for fn in filenames:
                abspath = os.path.join(dirpath, fn)
                if os.path.islink(abspath):
                    continue
                rel = os.path.relpath(abspath, root)
                yield (abspath, repo, rel)

    def reset(self):
        self.conn.executescript("DELETE FROM files; DELETE FROM trigrams; DELETE FROM meta;")
        self.conn.commit()

    def index_path(self, root: str, repo: str = None, workers: int = 0,
                   ignore_dirs: set = None, on_progress=None) -> dict:
        """Index one directory/repo. Incremental: unchanged files are skipped,
        changed files re-indexed, deleted files removed."""
        root = os.path.abspath(root)
        if repo is None:
            repo = os.path.basename(root.rstrip(os.sep)) or "root"
        ignore = DEFAULT_IGNORE_DIRS | (ignore_dirs or set())

        existing = {}
        for fid, path, size, mtime in self.conn.execute(
                "SELECT id, path, size, mtime FROM files WHERE repo=?", (repo,)):
            existing[path] = (fid, size, mtime)

        tasks, seen = [], set()
        for abspath, rp, rel in self._gather(root, repo, ignore):
            seen.add(rel)
            prev = existing.get(rel)
            if prev:
                try:
                    st = os.stat(abspath)
                    if int(st.st_size) == prev[1] and abs(st.st_mtime - prev[2]) < 1e-6:
                        continue  # unchanged
                except OSError:
                    pass
            tasks.append((abspath, repo, rel))

        # Delete files that vanished from the tree.
        removed = [p for p in existing if p not in seen]
        for p in removed:
            fid = existing[p][0]
            self.conn.execute("DELETE FROM trigrams WHERE file_id=?", (fid,))
            self.conn.execute("DELETE FROM files WHERE id=?", (fid,))

        stats = {"repo": repo, "scanned": len(seen), "indexed": 0,
                 "skipped_unchanged": len(seen) - len(tasks), "removed": len(removed)}

        def handle(rec):
            if not rec:
                return
            self._upsert(rec)
            stats["indexed"] += 1
            if on_progress:
                on_progress(stats)

        if workers and workers > 1 and len(tasks) > 50:
            with ProcessPoolExecutor(max_workers=workers) as ex:
                for rec in ex.map(_process_file, tasks, chunksize=16):
                    handle(rec)
        else:
            for t in tasks:
                handle(_process_file(t))

        self.conn.execute("INSERT INTO meta(key,value) VALUES('last_indexed',?) "
                          "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                          (str(time.time()),))
        self.conn.commit()
        return stats

    def _upsert(self, rec: dict):
        cur = self.conn.execute("SELECT id FROM files WHERE repo=? AND path=?",
                                (rec["repo"], rec["path"]))
        row = cur.fetchone()
        if row:
            fid = row[0]
            self.conn.execute("DELETE FROM trigrams WHERE file_id=?", (fid,))
            self.conn.execute(
                "UPDATE files SET abspath=?,lang=?,size=?,mtime=?,sha=?,nlines=?,content=? "
                "WHERE id=?",
                (rec["abspath"], rec["lang"], rec["size"], rec["mtime"], rec["sha"],
                 rec["nlines"], rec["content"], fid))
        else:
            cur = self.conn.execute(
                "INSERT INTO files(repo,path,abspath,lang,size,mtime,sha,nlines,content) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (rec["repo"], rec["path"], rec["abspath"], rec["lang"], rec["size"],
                 rec["mtime"], rec["sha"], rec["nlines"], rec["content"]))
            fid = cur.lastrowid
        self.conn.executemany("INSERT INTO trigrams(tri,file_id) VALUES(?,?)",
                              [(t, fid) for t in rec["tris"]])

    # -- stats --------------------------------------------------------------
    def stats(self) -> dict:
        c = self.conn
        nfiles = c.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        nlines = c.execute("SELECT COALESCE(SUM(nlines),0) FROM files").fetchone()[0]
        nbytes = c.execute("SELECT COALESCE(SUM(size),0) FROM files").fetchone()[0]
        repos = c.execute("SELECT repo, COUNT(*) FROM files GROUP BY repo ORDER BY 2 DESC").fetchall()
        langs = c.execute("SELECT COALESCE(NULLIF(lang,''),'other'), COUNT(*) FROM files "
                          "GROUP BY 1 ORDER BY 2 DESC").fetchall()
        return {"files": nfiles, "lines": nlines, "bytes": nbytes,
                "repos": repos, "langs": langs}
