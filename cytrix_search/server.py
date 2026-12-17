"""FastAPI web app: a faceted search UI plus a JSON API over the index."""

from __future__ import annotations

import html

from .index import DEFAULT_DB, Index
from .search import Searcher

try:
    from fastapi import FastAPI, Query
    from fastapi.responses import HTMLResponse, JSONResponse
except Exception as e:  # pragma: no cover
    raise SystemExit("FastAPI is required for the web UI: pip install fastapi uvicorn") from e


def create_app(db_path: str = DEFAULT_DB) -> "FastAPI":
    app = FastAPI(title="CYTRIX Code Search", docs_url="/api/docs")

    @app.get("/api/stats")
    def api_stats():
        idx = Index(db_path)
        try:
            return idx.stats()
        finally:
            idx.close()

    @app.get("/api/facets")
    def api_facets():
        s = Searcher(db_path)
        try:
            return s.facets()
        finally:
            s.close()

    @app.get("/api/search")
    def api_search(q: str = Query(...), mode: str = "literal", repo: str = "",
                   lang: str = "", path: str = "", case: bool = False,
                   context: int = 2, limit: int = 100):
        s = Searcher(db_path)
        try:
            return JSONResponse(s.search(
                q, mode=mode,
                repo=[r for r in repo.split(",") if r] or None,
                lang=[l for l in lang.split(",") if l] or None,
                path_glob=path or None, case=case,
                context=max(0, min(context, 10)), limit=max(1, min(limit, 500))))
        finally:
            s.close()

    @app.get("/", response_class=HTMLResponse)
    def home():
        return HTMLResponse(INDEX_HTML)

    return app


def serve(db_path: str = DEFAULT_DB, host: str = "127.0.0.1", port: int = 8000):
    import uvicorn
    uvicorn.run(create_app(db_path), host=host, port=port, log_level="warning")


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CYTRIX Code Search</title>
<style>
 :root{--bg:#0b1020;--panel:#121a2e;--line:#22304d;--fg:#e6edf7;--mut:#8aa0c2;--acc:#38bdf8;--hl:#fde047;}
 *{box-sizing:border-box} body{margin:0;background:var(--bg);color:var(--fg);
   font:14px/1.5 -apple-system,Segoe UI,Roboto,Arial,sans-serif}
 header{padding:14px 20px;border-bottom:1px solid var(--line);display:flex;gap:16px;align-items:center;
   position:sticky;top:0;background:var(--bg);z-index:5}
 .brand{font-weight:800;letter-spacing:.5px;color:var(--acc);font-size:18px}
 .brand small{color:var(--mut);font-weight:500;margin-left:8px;font-size:12px}
 .wrap{display:flex;gap:0;min-height:calc(100vh - 56px)}
 aside{width:230px;border-right:1px solid var(--line);padding:16px;flex:none}
 main{flex:1;padding:16px 20px;min-width:0}
 .searchbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
 input[type=text]{flex:1;min-width:240px;background:var(--panel);border:1px solid var(--line);
   color:var(--fg);padding:10px 12px;border-radius:8px;font-size:15px;font-family:ui-monospace,Menlo,Consolas,monospace}
 select,input[type=text].sm{background:var(--panel);border:1px solid var(--line);color:var(--fg);
   padding:8px 10px;border-radius:8px}
 label.chk{display:flex;gap:6px;align-items:center;color:var(--mut);cursor:pointer}
 button{background:var(--acc);border:none;color:#04121f;font-weight:700;padding:10px 18px;
   border-radius:8px;cursor:pointer}
 h4{color:var(--mut);text-transform:uppercase;font-size:11px;letter-spacing:.08em;margin:18px 0 8px}
 .facet{display:block;color:var(--fg);padding:3px 0;cursor:pointer;font-size:13px}
 .facet input{margin-right:6px}
 .meta{color:var(--mut);margin:10px 0}
 .file{border:1px solid var(--line);border-radius:10px;margin:12px 0;overflow:hidden;background:var(--panel)}
 .file .fhead{display:flex;justify-content:space-between;gap:10px;padding:9px 12px;background:#0f1830;
   border-bottom:1px solid var(--line);align-items:center}
 .fpath{font-family:ui-monospace,Menlo,Consolas,monospace;color:var(--acc);word-break:break-all}
 .badge{background:#1e2b47;color:var(--mut);border-radius:999px;padding:1px 9px;font-size:11px;margin-left:6px}
 pre{margin:0;padding:8px 0;overflow-x:auto;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px}
 .ln{display:flex} .ln .n{color:#51607e;width:56px;text-align:right;padding-right:12px;user-select:none;flex:none}
 .ln.hit{background:#17233f} .ln .c{white-space:pre}
 mark{background:var(--hl);color:#111;border-radius:2px}
 .empty{color:var(--mut);padding:40px;text-align:center}
 .spin{color:var(--acc)}
 kbd{background:#1e2b47;border-radius:4px;padding:1px 6px;border:1px solid var(--line);font-size:11px}
</style></head><body>
<header>
  <div class="brand">CYTRIX&nbsp;CODE SEARCH<small>fast indexed code search</small></div>
  <div style="flex:1"></div>
  <div class="meta" id="idxstats"></div>
</header>
<div class="wrap">
  <aside>
    <h4>Repositories</h4><div id="repos"></div>
    <h4>Languages</h4><div id="langs"></div>
  </aside>
  <main>
    <div class="searchbar">
      <input id="q" type="text" placeholder="Search code…  (try a function name, a string, or a regex)" autofocus>
      <select id="mode" title="Match mode">
        <option value="literal">literal</option>
        <option value="regex">regex</option>
        <option value="word">whole word</option>
        <option value="fuzzy">fuzzy</option>
      </select>
      <input id="path" class="sm" type="text" placeholder="path glob e.g. src/**/*.py" style="width:200px">
      <label class="chk"><input type="checkbox" id="case"> case</label>
      <button id="go">Search</button>
    </div>
    <div class="meta" id="status">Type a query and press <kbd>Enter</kbd>.</div>
    <div id="results"></div>
  </main>
</div>
<script>
const $=s=>document.querySelector(s);
let selRepos=new Set(), selLangs=new Set();

function esc(s){return s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
function hl(line,q,mode,cs){
  let e=esc(line);
  if(!q||mode==='fuzzy')return e;
  try{
    let pat = mode==='regex'? q : q.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    if(mode==='word')pat='\\b'+pat+'\\b';
    const rx=new RegExp('('+pat+')', cs?'g':'gi');
    return e.replace(rx,'<mark>$1</mark>');
  }catch(_){return e;}
}
async function loadStats(){
  const s=await (await fetch('/api/stats')).json();
  $('#idxstats').textContent=`${s.files.toLocaleString()} files · ${s.lines.toLocaleString()} lines · ${s.repos.length} repos`;
  const f=await (await fetch('/api/facets')).json();
  $('#repos').innerHTML=f.repos.map(r=>`<label class="facet"><input type="checkbox" data-r="${esc(r)}">${esc(r)}</label>`).join('')||'<span class=meta>none</span>';
  $('#langs').innerHTML=f.langs.map(l=>`<label class="facet"><input type="checkbox" data-l="${esc(l)}">${esc(l)}</label>`).join('')||'<span class=meta>none</span>';
  document.querySelectorAll('[data-r]').forEach(c=>c.onchange=()=>{c.checked?selRepos.add(c.dataset.r):selRepos.delete(c.dataset.r);run();});
  document.querySelectorAll('[data-l]').forEach(c=>c.onchange=()=>{c.checked?selLangs.add(c.dataset.l):selLangs.delete(c.dataset.l);run();});
}
async function run(){
  const q=$('#q').value.trim(); if(!q){$('#results').innerHTML='';$('#status').textContent='Type a query and press Enter.';return;}
  const mode=$('#mode').value, cs=$('#case').checked;
  const p=new URLSearchParams({q,mode,case:cs,context:2,limit:100});
  if($('#path').value)p.set('path',$('#path').value);
  if(selRepos.size)p.set('repo',[...selRepos].join(','));
  if(selLangs.size)p.set('lang',[...selLangs].join(','));
  $('#status').innerHTML='<span class=spin>Searching…</span>';
  const t0=performance.now();
  let d; try{ d=await (await fetch('/api/search?'+p)).json(); }catch(e){$('#status').textContent='Request failed.';return;}
  const ms=Math.round(performance.now()-t0);
  if(d.error){$('#status').textContent=d.error;$('#results').innerHTML='';return;}
  $('#status').innerHTML=`${d.stats.files_matched} file(s) · scanned ${d.stats.files_scanned} · ${ms} ms`+(d.stats.truncated?' · showing first 100':'');
  if(!d.results.length){$('#results').innerHTML='<div class=empty>No matches.</div>';return;}
  $('#results').innerHTML=d.results.map(f=>{
    const rows=f.matches.map(m=>{
      const ctxB=m.before.map((l,i)=>`<div class="ln"><span class="n">${m.lineno-m.before.length+i}</span><span class="c">${esc(l)}</span></div>`).join('');
      const ctxA=m.after.map((l,i)=>`<div class="ln"><span class="n">${m.lineno+1+i}</span><span class="c">${esc(l)}</span></div>`).join('');
      const hit=`<div class="ln hit"><span class="n">${m.lineno}</span><span class="c">${hl(m.line,q,mode,cs)}</span></div>`;
      return ctxB+hit+ctxA;
    }).join('<div class="ln"><span class="n">⋯</span><span class="c"></span></div>');
    return `<div class="file"><div class="fhead"><span class="fpath">${esc(f.repo)} / ${esc(f.path)}</span>
      <span><span class="badge">${esc(f.lang||'text')}</span><span class="badge">${f.total_matches} hit${f.total_matches>1?'s':''}</span></span></div>
      <pre>${rows}</pre></div>`;
  }).join('');
}
$('#go').onclick=run;
$('#q').addEventListener('keydown',e=>{if(e.key==='Enter')run();});
$('#mode').onchange=run; $('#case').onchange=run; $('#path').addEventListener('keydown',e=>{if(e.key==='Enter')run();});
loadStats();
</script></body></html>"""
