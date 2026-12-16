# CYTRIX Search

A fast, indexed code search engine with a CLI **and** a self-hosted web UI —
built as a more capable alternative to [Hound](https://github.com/hound-search/hound).

It keeps a persistent **trigram index** in SQLite (the Google Code Search /
Russ Cox technique), so a search narrows millions of lines to a handful of
candidate files before matching. On top of that it adds what plain regex-grep
tools don't have:

- **Four match modes** — `literal`, `regex`, whole-`word`, and `fuzzy`
  (catches typos / near-misses via edit distance).
- **Rich filters** — by repository, language, and path glob, with optional
  case sensitivity.
- **Relevance ranking** — more matches, hits in the filename, shallower paths
  and more recent files rank higher (Hound returns results unranked).
- **Incremental indexing** — re-indexing only touches changed files and drops
  deleted ones.
- **Both front-ends** — a coloured terminal CLI and a faceted dark web UI over
  a JSON API.

## Install

```bash
pip install fastapi uvicorn           # only needed for the web UI
# the CLI itself needs only the Python 3.9+ standard library
```

Put the `cytrix_search/` folder somewhere on your path / project and run it with
`python -m cytrix_search`.

## Quick start

```bash
# 1. Index one or more repos (each top folder becomes a "repo" name)
python -m cytrix_search index ~/code/project-a ~/code/project-b

# 2a. Search from the terminal
python -m cytrix_search search "generate_token"
python -m cytrix_search search 'def\s+\w+_token' --mode regex --lang Python
python -m cytrix_search search "login" --mode word --repo project-a
python -m cytrix_search search "genrate_token" --mode fuzzy        # finds typos
python -m cytrix_search search "api_key" --path 'src/**/*.js' --case

# 2b. …or launch the web UI
python -m cytrix_search serve --port 8000        # then open http://127.0.0.1:8000

# index stats
python -m cytrix_search stats
```

By default the index lives at `data/cytrix-search.db`; override with `--db`.

## Commands

| Command | What it does |
|---|---|
| `index <paths...>` | Build/update the index. `--name`, `--workers N`, `--reset`. |
| `search <query>` | Terminal search. `--mode`, `--repo`, `--lang`, `--path`, `--case`, `--context`, `--limit`. |
| `serve` | Run the web UI + JSON API. `--host`, `--port`. |
| `stats` | Show file/line counts and repo/language breakdown. |

## Web API

- `GET /api/search?q=...&mode=literal&repo=a,b&lang=Python&path=src/**&case=false&context=2&limit=100`
- `GET /api/stats` · `GET /api/facets` · `GET /` (the UI) · `GET /api/docs` (OpenAPI)

## Keeping the index fresh

Re-run `index` on a schedule (cron / Task Scheduler) — it's incremental, so it's
cheap:

```cron
*/10 * * * * cd /path/to/tool && python -m cytrix_search index ~/code/* >/dev/null 2>&1
```

## Notes & limits

- The index stores file **content**, so the DB is roughly the size of your
  source (fine for personal/team repos; for very large monorepos you'd shard or
  move to a Go/Rust engine).
- Complex regexes with top-level alternation can't be trigram-accelerated and
  fall back to a full scan — correct, just slower.
- `fuzzy` mode is token-based edit-distance matching; great for typos, not a
  substitute for semantic search.
- Binary files, anything over 1.5 MB, and common junk dirs (`.git`,
  `node_modules`, `venv`, …) are skipped automatically.
