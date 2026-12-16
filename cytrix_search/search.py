"""Search: narrow candidate files by trigram, then match line-by-line.

Modes:
  literal  — exact substring (trigram-accelerated)
  regex    — Python regular expression (trigram-accelerated when a mandatory
             literal run can be extracted, otherwise a full scan)
  word     — whole-word literal (\\bword\\b)
  fuzzy    — approximate: query tokens matched within a small edit distance

Filters: repo, language, path glob, case sensitivity.
Results are ranked: more matches, a hit in the filename, shallower paths and
more recently modified files all rank higher.
"""

from __future__ import annotations

import fnmatch
import re
import sqlite3

from .index import DEFAULT_DB, trigrams

_LITERAL_RUN = re.compile(r"[A-Za-z0-9_]{3,}")


def _regex_literals(pattern: str):
    """Pull alphanumeric literal runs (>=3 chars) out of a regex, skipping
    anything right after an escape. Used only to accelerate; correctness is
    guaranteed by the real regex match afterwards."""
    # crude: if the pattern has top-level alternation we cannot require any run
    depth = 0
    for i, ch in enumerate(pattern):
        if ch == "\\":
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "|" and depth == 0:
            return []  # alternation: no single mandatory literal
    # strip escapes then grab runs
    cleaned = re.sub(r"\\.", " ", pattern)
    return _LITERAL_RUN.findall(cleaned)


def _levenshtein(a: str, b: str, maxd: int) -> int:
    if abs(len(a) - len(b)) > maxd:
        return maxd + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        best = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            cur.append(v)
            best = min(best, v)
        if best > maxd:
            return maxd + 1
        prev = cur
    return prev[-1]


class Match:
    __slots__ = ("lineno", "line", "before", "after")

    def __init__(self, lineno, line, before, after):
        self.lineno, self.line, self.before, self.after = lineno, line, before, after

    def as_dict(self):
        return {"lineno": self.lineno, "line": self.line,
                "before": self.before, "after": self.after}


class FileResult:
    def __init__(self, fid, repo, path, lang, nlines, mtime):
        self.fid, self.repo, self.path = fid, repo, path
        self.lang, self.nlines, self.mtime = lang, nlines, mtime
        self.matches = []
        self.total_matches = 0
        self.score = 0.0

    def as_dict(self):
        return {"repo": self.repo, "path": self.path, "lang": self.lang,
                "nlines": self.nlines, "total_matches": self.total_matches,
                "score": round(self.score, 2),
                "matches": [m.as_dict() for m in self.matches]}


class Searcher:
    def __init__(self, db_path: str = DEFAULT_DB):
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row

    def close(self):
        self.conn.close()

    def _candidate_ids(self, needed_trigrams):
        if not needed_trigrams:
            return None  # => scan all
        tl = list(needed_trigrams)
        placeholders = ",".join("?" * len(tl))
        q = (f"SELECT file_id FROM trigrams WHERE tri IN ({placeholders}) "
             f"GROUP BY file_id HAVING COUNT(DISTINCT tri)=?")
        rows = self.conn.execute(q, (*tl, len(tl)))
        return {r[0] for r in rows}

    def _iter_files(self, ids, repo, lang, path_glob):
        where, params = [], []
        if ids is not None:
            if not ids:
                return
            where.append(f"id IN ({','.join('?' * len(ids))})")
            params.extend(ids)
        if repo:
            where.append(f"repo IN ({','.join('?' * len(repo))})")
            params.extend(repo)
        if lang:
            where.append(f"lang IN ({','.join('?' * len(lang))})")
            params.extend(lang)
        sql = "SELECT id,repo,path,lang,nlines,mtime,content FROM files"
        if where:
            sql += " WHERE " + " AND ".join(where)
        for row in self.conn.execute(sql, params):
            if path_glob and not fnmatch.fnmatch(row["path"], path_glob):
                continue
            yield row

    def search(self, query: str, mode: str = "literal", repo=None, lang=None,
               path_glob: str = None, case: bool = False, context: int = 2,
               limit: int = 100, max_per_file: int = 20) -> dict:
        repo = [repo] if isinstance(repo, str) else repo
        lang = [lang] if isinstance(lang, str) else lang
        flags = 0 if case else re.IGNORECASE

        # Build the line predicate + the trigrams we can require.
        needed = set()
        fuzzy_tokens = None
        if mode == "regex":
            try:
                rx = re.compile(query, flags)
            except re.error as e:
                return {"error": f"invalid regex: {e}", "results": [], "stats": {}}
            lits = _regex_literals(query)
            if lits:
                # require trigrams of the single longest literal run (safe subset)
                needed = trigrams(max(lits, key=len))
            predicate = lambda line: rx.search(line)
        elif mode == "word":
            rx = re.compile(r"\b" + re.escape(query) + r"\b", flags)
            needed = trigrams(query)
            predicate = lambda line: rx.search(line)
        elif mode == "fuzzy":
            fuzzy_tokens = [t for t in re.findall(r"\w+", query.lower()) if len(t) >= 3]
            maxd = 1 if len(query) <= 6 else 2
            def predicate(line, _toks=fuzzy_tokens, _d=maxd):
                words = re.findall(r"\w+", line.lower())
                for qt in _toks:
                    if any(_levenshtein(qt, w, _d) <= _d for w in words):
                        return True
                return False
            needed = set()  # fuzzy cannot use exact trigrams
        else:  # literal
            mode = "literal"
            needed = trigrams(query)
            if case:
                predicate = lambda line: query in line
            else:
                ql = query.lower()
                predicate = lambda line: ql in line.lower()

        candidate_ids = self._candidate_ids(needed)

        results = []
        scanned = 0
        for row in self._iter_files(candidate_ids, repo, lang, path_glob):
            scanned += 1
            content = row["content"]
            # quick reject for literal/word without reading line by line
            if mode in ("literal", "word") and not case and query.lower() not in content.lower():
                continue
            lines = content.split("\n")
            fr = FileResult(row["id"], row["repo"], row["path"], row["lang"],
                            row["nlines"], row["mtime"])
            for i, line in enumerate(lines):
                try:
                    hit = predicate(line)
                except Exception:
                    hit = False
                if hit:
                    fr.total_matches += 1
                    if len(fr.matches) < max_per_file:
                        before = lines[max(0, i - context):i]
                        after = lines[i + 1:i + 1 + context]
                        fr.matches.append(Match(i + 1, line, before, after))
            if fr.total_matches:
                fr.score = self._score(fr, query)
                results.append(fr)

        results.sort(key=lambda r: r.score, reverse=True)
        truncated = len(results) > limit
        results = results[:limit]
        return {
            "query": query, "mode": mode,
            "results": [r.as_dict() for r in results],
            "stats": {"files_scanned": scanned, "files_matched": len(results),
                      "truncated": truncated},
        }

    @staticmethod
    def _score(fr: FileResult, query: str) -> float:
        import math
        score = math.log1p(fr.total_matches) * 2.0
        base = fr.path.rsplit("/", 1)[-1]
        if query.lower() in base.lower():
            score += 5.0                      # hit in the filename
        score += max(0.0, 3.0 - fr.path.count("/") * 0.4)   # shallower = better
        score += min(2.0, fr.mtime / 2.0e9)  # mild recency nudge
        return score

    # facets for the web UI dropdowns
    def facets(self):
        repos = [r[0] for r in self.conn.execute(
            "SELECT repo FROM files GROUP BY repo ORDER BY COUNT(*) DESC")]
        langs = [r[0] for r in self.conn.execute(
            "SELECT lang FROM files WHERE lang<>'' GROUP BY lang ORDER BY COUNT(*) DESC")]
        return {"repos": repos, "langs": langs}
