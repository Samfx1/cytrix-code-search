"""Command-line interface for CYTRIX Code Search."""

from __future__ import annotations

import argparse
import sys
import time

from . import __version__
from .index import DEFAULT_DB, Index
from .search import Searcher

_TTY = sys.stdout.isatty()


class C:
    R = "\033[0m"; B = "\033[1m"; DIM = "\033[2m"
    RED = "\033[31m"; GRN = "\033[32m"; YEL = "\033[33m"
    CYN = "\033[36m"; GRY = "\033[90m"; MAG = "\033[35m"


def c(s, col):
    return f"{col}{s}{C.R}" if _TTY else s


BANNER = r"""
  ██████╗██╗   ██╗████████╗██████╗ ██╗██╗  ██╗
 ██╔════╝╚██╗ ██╔╝╚══██╔══╝██╔══██╗██║╚██╗██╔╝
 ██║      ╚████╔╝    ██║   ██████╔╝██║ ╚███╔╝
 ██║       ╚██╔╝     ██║   ██╔══██╗██║ ██╔██╗
 ╚██████╗   ██║      ██║   ██║  ██║██║██╔╝ ██╗
  ╚═════╝   ╚═╝      ╚═╝   ╚═╝  ╚═╝╚═╝╚═╝  ╚═╝
"""


def banner():
    print(c(BANNER, C.CYN + C.B) if _TTY else BANNER)
    print(c("        SEARCH EVERYTHING  ·  FIND IT FAST", C.B + C.MAG))
    print()
    for i, s in enumerate([
        f"=[ CYTRIX Code Search v{__version__} — indexed code search engine ]",
        "+ -- --=[ trigram index · regex/literal/word/fuzzy · rich filters ]",
        "+ -- --=[ CLI + self-hosted web UI · by CYTRIX ]",
    ]):
        print(c("       " + s, C.GRY if i else C.B))
    print()


def _fmt_int(n):
    return f"{n:,}"


def cmd_index(a):
    idx = Index(a.db)
    if a.reset:
        idx.reset()
        print(c("  Index reset.", C.YEL))
    t0 = time.time()
    totals = {"indexed": 0, "scanned": 0, "skipped_unchanged": 0, "removed": 0}
    for path in a.paths:
        name = a.name if (a.name and len(a.paths) == 1) else None
        print(c(f"  Indexing {path} ...", C.B))
        st = idx.index_path(path, repo=name, workers=a.workers)
        for k in totals:
            totals[k] += st.get(k, 0)
        print(f"    repo={st['repo']}  indexed={st['indexed']}  "
              f"unchanged={st['skipped_unchanged']}  removed={st['removed']}")
    dt = time.time() - t0
    s = idx.stats()
    idx.close()
    print(c(f"\n  Done in {dt:.1f}s — index now holds "
            f"{_fmt_int(s['files'])} files, {_fmt_int(s['lines'])} lines.", C.GRN))


def cmd_search(a):
    s = Searcher(a.db)
    res = s.search(a.query, mode=a.mode,
                   repo=a.repo.split(",") if a.repo else None,
                   lang=a.lang.split(",") if a.lang else None,
                   path_glob=a.path, case=a.case,
                   context=a.context, limit=a.limit)
    s.close()
    if res.get("error"):
        print(c("  " + res["error"], C.RED)); return 1
    st = res["stats"]
    print(c(f"\n  {st['files_matched']} file(s) matched · scanned "
            f"{st['files_scanned']} files"
            + (" · showing first %d" % a.limit if st["truncated"] else ""), C.GRY))
    for f in res["results"]:
        print()
        print(c(f"  {f['repo']} / {f['path']}", C.CYN + C.B)
              + c(f"  [{f['lang'] or 'text'}] {f['total_matches']} hit(s)", C.GRY))
        for m in f["matches"]:
            for off, bl in enumerate(m["before"]):
                print(c(f"    {m['lineno']-len(m['before'])+off:>5} ", C.GRY) + c(bl, C.DIM))
            print(c(f"    {m['lineno']:>5} ", C.GRY) + c(m["line"], C.YEL))
            for off, al in enumerate(m["after"]):
                print(c(f"    {m['lineno']+1+off:>5} ", C.GRY) + c(al, C.DIM))
    print()
    return 0


def cmd_stats(a):
    idx = Index(a.db)
    s = idx.stats(); idx.close()
    print(c(f"\n  Index: {a.db}", C.B))
    print(f"  Files : {_fmt_int(s['files'])}")
    print(f"  Lines : {_fmt_int(s['lines'])}")
    print(f"  Size  : {s['bytes']/1e6:.1f} MB of source")
    print(c("\n  Repositories:", C.B))
    for repo, n in s["repos"]:
        print(f"    {repo:<30} {_fmt_int(n)} files")
    print(c("\n  Languages:", C.B))
    for lang, n in s["langs"][:15]:
        print(f"    {lang:<20} {_fmt_int(n)}")
    print()


def cmd_serve(a):
    from .server import serve
    url = f"http://{a.host}:{a.port}"
    print(c(f"  Web UI → {url}", C.GRN + C.B))
    print(c("  (Ctrl-C to stop)\n", C.GRY))
    serve(a.db, host=a.host, port=a.port)


def build_parser():
    p = argparse.ArgumentParser(prog="cytrix-search",
                                description="CYTRIX Code Search — fast indexed code search.")
    p.add_argument("--db", default=DEFAULT_DB, help=f"Index database path (default {DEFAULT_DB}).")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("index", help="Index one or more directories/repos.")
    pi.add_argument("paths", nargs="+", help="Directories (repo roots) to index.")
    pi.add_argument("--name", help="Repo name (only when indexing a single path).")
    pi.add_argument("--workers", type=int, default=0, help="Parallel workers (0 = serial).")
    pi.add_argument("--reset", action="store_true", help="Wipe the index first.")
    pi.set_defaults(func=cmd_index)

    ps = sub.add_parser("search", help="Search the index from the terminal.")
    ps.add_argument("query")
    ps.add_argument("--mode", choices=["literal", "regex", "word", "fuzzy"], default="literal")
    ps.add_argument("--repo", help="Comma-separated repo filter.")
    ps.add_argument("--lang", help="Comma-separated language filter (e.g. Python,Go).")
    ps.add_argument("--path", help="Path glob filter, e.g. 'src/**/*.py'.")
    ps.add_argument("--case", action="store_true", help="Case-sensitive match.")
    ps.add_argument("--context", type=int, default=2, help="Context lines (default 2).")
    ps.add_argument("--limit", type=int, default=100, help="Max files to show.")
    ps.set_defaults(func=cmd_search)

    pst = sub.add_parser("stats", help="Show index statistics.")
    pst.set_defaults(func=cmd_stats)

    pv = sub.add_parser("serve", help="Run the web UI + API.")
    pv.add_argument("--host", default="127.0.0.1")
    pv.add_argument("--port", type=int, default=8000)
    pv.set_defaults(func=cmd_serve)
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    # banner on the interactive commands
    if argv and argv[0] in ("serve", "index", "stats") or not argv:
        banner()
    p = build_parser()
    args = p.parse_args(argv)
    try:
        return args.func(args) or 0
    except KeyboardInterrupt:
        print(c("\n  Interrupted.", C.RED))
        return 130


if __name__ == "__main__":
    sys.exit(main())
