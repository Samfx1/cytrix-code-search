# CYTRIX Code Search

Find functions, strings and patterns across local projects from the terminal or a browser. CYTRIX stores source text and a trigram index in SQLite. You can search offline and refresh the index when your code changes.

## First search

You need Git to clone the repository and Python 3.9 or newer with SQLite. The terminal commands use only the Python standard library. On Windows, use `py` in place of `python3`.

### 1. Get the code

If you already extracted the ZIP, open a terminal in the folder containing `README.md` and skip to step 2. Otherwise, use a GitHub account with access to this repository.

```bash
git clone https://github.com/Samfx1/cytrix-code-search.git
cd cytrix-code-search
python3 --version
```

### 2. Index this tool's source files

```bash
python3 -m cytrix_search index ./cytrix_search --name demo
python3 -m cytrix_search stats
```

The first run should index six Python files under the name `demo`. Keep running commands from the same directory so they use the same database.

### 3. Find the search engine

```bash
python3 -m cytrix_search search "class Searcher" --repo demo --context 1
```

Look for `demo / search.py` and the line `class Searcher:`. The number to the left is the source line number. Use `--context 0` to show just the matching lines.

## Search your own code

Replace `/path/to/project` with a local directory. If the project is on GitHub, clone it first.

```bash
python3 -m cytrix_search index "/path/to/project" --name myapp
python3 -m cytrix_search search "TODO" --repo myapp
```

Repeat the same index command after editing files or pulling changes. CYTRIX skips unchanged files and removes deleted paths. Without `--name`, each directory's last path component identifies the project. Give folders with identical names separate labels by indexing them one at a time.

### More examples with the demo index

| Goal | Command |
| --- | --- |
| Match a case-sensitive string | `python3 -m cytrix_search search "class Index" --case --repo demo` |
| Find whole words in Python files | `python3 -m cytrix_search search trigrams --mode word --lang Python --repo demo` |
| List command handlers with a regular expression | `python3 -m cytrix_search search "^def cmd_" --mode regex --path "cli.py" --repo demo` |
| Allow a typo in a function name | `python3 -m cytrix_search search index_pth --mode fuzzy --repo demo` |

Use `--limit 5` for the top five files. Results are ranked by matching lines, filename, path depth and modification time. Fuzzy matching compares tokens of at least three characters and ignores case. Regular expressions operate one line at a time. For complex patterns with optional groups or alternatives, verify results against the source because the index filter can miss matches.

Run `python3 -m cytrix_search search --help` for all search options.

## Optional local web interface

After indexing, install FastAPI and Uvicorn in a virtual environment. On macOS or Linux, run the following from the same directory.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m cytrix_search serve --port 8000
```

On Windows in PowerShell, use these commands.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m cytrix_search serve --port 8000
```

Open [the search page](http://127.0.0.1:8000), type `class Searcher`, and press **Enter**. Select a repository or language in the sidebar to narrow the results. Stop the server with **Ctrl+C**.

The [API docs](http://127.0.0.1:8000/api/docs) describe the endpoints. To try one, run this in another terminal while the server is running.

```bash
curl "http://127.0.0.1:8000/api/search?q=Searcher&repo=demo&context=0"
```

## Index storage and privacy

- The database at `data/cytrix-search.db` stores copies of file contents and local paths. Keep it private. The web interface has no login, so keep it on `127.0.0.1`.
- Index only folders you intend to search. CYTRIX skips common directories such as `.git` and `node_modules`, binary files and files over 1,500,000 bytes. It does **not** apply your `.gitignore` rules and can include `.env` files.
- To isolate projects, place `--db` before the command, for example `python3 -m cytrix_search --db data/demo.db index ./cytrix_search`. Use the same option for search, stats and serve.
- `index --reset` clears every project in the selected database before indexing. Leave it off for routine updates.

## License

[MIT](LICENSE) · Copyright 2026 CYTRIX
