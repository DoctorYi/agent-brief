#!/usr/bin/env python3
"""Agent Brief — daily 5-item digest on building LLM agents.

Sources: Hacker News (Algolia public API) + arXiv (Atom API).
Editor: Cloudflare Workers AI (@cf/meta/llama-3.3-70b-instruct-fp8-fast).
Output: docs/<date>.html, docs/index.html, docs/feed.xml, data/issues.json
"""
import os, re, json, sys, html, time, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(ROOT, "docs")
DATA = os.path.join(ROOT, "data")
os.makedirs(DOCS, exist_ok=True); os.makedirs(DATA, exist_ok=True)
CF_ACCT = "9291f10a3daefb6b59bebbf128511640"
MODEL = "@cf/openai/gpt-oss-20b"
UA = "Mozilla/5.0 (compatible; AgentBriefBot/1.0; +https://doctoryi.github.io/agent-brief/)"
NOW = datetime.now(timezone.utc)

def get(url, headers=None, data=None, timeout=45, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=dict({"User-Agent": UA}, **(headers or {})))
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            last = e; time.sleep(1.5 * (i + 1))
    raise last

def fetch_hn(since):
    queries = ["AI agent", "agentic", "MCP", "context engineering", "LLM", "harness", "coding agent", "model context protocol"]
    out = {}
    for q in queries:
        params = {"query": q, "tags": "story",
                  "numericFilters": f"created_at_i>={since}", "hitsPerPage": 50}
        try:
            d = json.loads(get("https://hn.algolia.com/api/v1/search_by_date?" + urllib.parse.urlencode(params)))
        except Exception as e:
            print("hn fail", q, e, file=sys.stderr); continue
        for h in d.get("hits", []):
            oid = h.get("objectID")
            if not oid or oid in out: continue
            if h.get("points", 0) < 15: continue
            out[oid] = {
                "id": "hn" + str(oid), "source": "HN", "title": (h.get("title") or "").strip(),
                "url": h.get("url") or f"https://news.ycombinator.com/item?id={oid}",
                "points": h.get("points", 0), "comments": h.get("num_comments", 0),
                "published": int(h.get("created_at_i", 0)),
                "raw": f"{(h.get('title') or '').strip()} — {(h.get('story_text') or '')[:400]}",
            }
        time.sleep(0.05)
    return sorted(out.values(), key=lambda x: -x["points"])

def fetch_arxiv(since):
    url = "https://export.arxiv.org/api/query?search_query=cat:cs.AI+OR+cat:cs.SE+OR+cat:cs.CL&start=0&max_results=100&sortBy=submittedDate&sortOrder=descending"
    try:
        xml = get(url, timeout=60)
    except Exception as e:
        print("arxiv fail", e, file=sys.stderr); return []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(xml)
    kw = re.compile(r"(?i)\b(agent|agents|agentic|tool use|tool-use|llm|language model|mcp|context engineering|benchmark|eval|harness|memory|reasoning)\b")
    out = []
    for e in root.findall("a:entry", ns):
        title = re.sub(r"\s+", " ", (e.findtext("a:title", "", ns) or "")).strip()
        summ = re.sub(r"\s+", " ", (e.findtext("a:summary", "", ns) or "")).strip()
        pub = e.findtext("a:published", "", ns) or ""
        link = e.findtext("a:id", "", ns) or ""
        try:
            ts = int(datetime.fromisoformat(pub.replace("Z", "+00:00")).timestamp())
        except Exception:
            ts = 0
        if ts < since - 86400: continue
        if not kw.search(title + " " + summ): continue
        out.append({"id": "ax" + link.rsplit("/", 1)[-1], "source": "arXiv", "title": title,
                    "url": link, "points": 0, "comments": 0, "published": ts,
                    "raw": summ[:700]})
        if len(out) >= 12: break
    return out

def pick_candidates(hn, ax):
    seen_titles = set(); cands = []
    for x in hn[:8]:
        cands.append(x); seen_titles.add(x["title"].lower())
    for x in ax:
        k = re.sub(r"\W+", " ", x["title"].lower()).strip()[:60]
        if k in seen_titles: continue
        cands.append(x); seen_titles.add(k)
        if len(cands) >= 16: break
    return cands

def call_ai(cands):
    lines = []
    for c in cands:
        pts = f"{c['points']} pts" if c["points"] else "paper"
        lines.append(f"[{c['id']}] ({c['source']}, {pts}) {c['title']}\n    {c['raw'][:650]}")
    prompt = (
        "You are the editor of 'Agent Brief', a daily 5-item digest for engineers building LLM/agent systems.\n"
        "From the candidates below, choose the 5 most useful TODAY for practitioners. Prefer concrete engineering: "
        "releases, tools, benchmarks, postmortems, papers with real results. Skip pure opinion, funding news, hype, and generic commentary. No duplicates.\n"
        "For each chosen item output a block with: ID (exact candidate id); SUM (40-70 words: (1) what the item is, "
        "(2) the key method/number/finding stated in the candidate text, (3) what is new if stated; use ONLY facts present in the candidate text, never invent numbers, benchmarks or claims; no hype adjectives); "
        "WHY (<=18 words: the concrete implication or action for an engineer building agents).\n"
        "Return exactly 5 blocks, each on three lines, and NOTHING else (no preamble, no numbering, no code fences):\n"
        "ID: <candidate id>\nSUM: <one-line summary>\nWHY: <one-line why>\n###\n\n"
        "CANDIDATES:\n" + "\n".join(lines)
    )
    body = json.dumps({"messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "max_tokens": 4000}).encode()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    errs = []
    for model in ["@cf/openai/gpt-oss-20b", "@cf/meta/llama-4-scout-17b-16e-instruct"]:
        try:
            txt = get(f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCT}/ai/run/{model}", headers={"Authorization": f"Bearer {token}", "content-type": "application/json"}, data=body, timeout=90, tries=2)
            d = json.loads(txt)
            content = d["result"]["choices"][0]["message"].get("content") or ""
            blocks = re.split(r"(?im)(?=^\s*(?:\d+[.)]\s*)?ID\s*:)", content)
            by_id = {c["id"]: c for c in cands}
            parsed, seen = [], set()
            for b in blocks:
                m_id = re.search(r"(?im)^\s*(?:\d+[.)]\s*)?ID\s*:\s*(\S+)", b)
                m_sum = re.search(r"(?ims)^\s*SUM(?:MARY)?\s*:\s*(.+?)(?=^\s*WHY\s*:|\Z)", b)
                m_why = re.search(r"(?im)^\s*WHY\s*:\s*(.+)$", b)
                if not (m_id and m_sum): continue
                c = by_id.get(m_id.group(1).strip())
                if not c or c["id"] in seen: continue
                seen.add(c["id"])
                parsed.append({"title": c["title"].strip(), "url": c["url"], "source": c["source"], "points": c["points"],
                               "summary": re.sub(r"\s+", " ", m_sum.group(1)).strip(),
                               "why": re.sub(r"\s+", " ", m_why.group(1)).strip() if m_why else ""})
            if len(parsed) >= 3:
                return parsed
            errs.append(f"{model}: only {len(parsed)} blocks")
        except Exception as e:
            errs.append(f"{model}: {e}")
    raise ValueError("; ".join(errs))

def fallback(cands):
    kw = re.compile(r"(?i)(agent|agents|agentic|llm|language model|mcp|context engineering|harness|tool use|prompt|openai|anthropic|claude|gpt|deepseek|qwen|gemini|eval|benchmark|reasoning)")
    ranked = sorted(cands, key=lambda c: (0 if kw.search(c["title"]) else 1, -c.get("points", 0)))
    items = []
    for c in ranked[:5]:
        raw = c["raw"]
        items.append({"title": c["title"], "url": c["url"], "source": c["source"], "points": c["points"],
                      "summary": (raw[:240] + ("…" if len(raw) > 240 else "")).strip(),
                      "why": ("Popular on HN today." if c["source"] == "HN" else "Recent arXiv paper.")})
    return items

def e(s): return html.escape(str(s or ""), quote=True)

STYLE = """body{margin:0;background:#fbfaf7;color:#1b1b1b;font:16px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:0 22px}header{padding:20px 0;border-bottom:1px solid #e5e2da}
.brand{font-weight:700;font-size:19px;letter-spacing:-.02em}.brand span{color:#b45309}
.sub{color:#666;font-size:13px;margin-top:4px}a{color:#b45309}h1{font-size:30px;letter-spacing:-.02em;margin:26px 0 4px}
.date{color:#777;font-size:13px;margin-bottom:24px}article{border-top:1px solid #e5e2da;padding:18px 0}
h2{font-size:19px;margin:0 0 6px;line-height:1.35}h2 a{color:#1b1b1b;text-decoration:none}h2 a:hover{text-decoration:underline}
.meta{font-size:12.5px;color:#777;margin:0 0 8px}.why{margin:8px 0 0;padding:8px 12px;background:#f5f1e8;border-radius:8px;font-size:14.5px}
footer{margin:36px 0 50px;padding-top:16px;border-top:1px solid #e5e2da;color:#777;font-size:13px}
.nav{font-size:13px;margin-top:8px}.nav a{margin-right:14px}"""

def page(title, body, date_str, desc):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(desc)}">
<link rel="alternate" type="application/rss+xml" title="Agent Brief" href="feed.xml">
<link rel="stylesheet" href="style.css"></head><body>
<header><div class="wrap"><div class="brand">Agent <span>Brief</span></div>
<div class="sub">Five concrete things for people building LLM agents. Evidence over hype. Daily.</div>
<div class="nav"><a href="index.html">Today</a><a href="archive.html">Archive</a><a href="feed.xml">RSS</a></div></div></header>
<main class="wrap">{body}</main>
<footer><div class="wrap">Agent Brief · generated from public sources (Hacker News, arXiv) · <a href="feed.xml">RSS</a> · <a href="archive.html">Archive</a></div></footer></body></html>"""

def issue_body(date_str, items):
    h = [f'<h1>Agent Brief — {e(date_str)}</h1><div class="date">{len(items)} items · auto-edited</div>']
    for it in items:
        src = e(it["source"])
        pts = f' · {it["points"]} pts' if it.get("points") else ""
        h.append(f'<article><h2><a href="{e(it["url"])}" rel="noopener" target="_blank">{e(it["title"])}</a></h2>'
                 f'<div class="meta">{src}{pts}</div><p>{e(it["summary"])}</p>'
                 + (f'<div class="why"><b>Why it matters:</b> {e(it["why"])}</div>' if it.get("why") else "")
                 + '</article>')
    return "".join(h)

def rss(issues):
    items = []
    for iss in issues[:14]:
        for it in iss["items"]:
            items.append(it)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rss version="2.0"><channel><title>Agent Brief</title><link>https://doctoryi.github.io/agent-brief/</link>',
           '<description>Five concrete things for people building LLM agents.</description><language>en</language>']
    for it in items[:40]:
        d = it.get("_date") or ""
        out.append(f'<item><title>{html.escape(it["title"])}</title><link>{html.escape(it["url"])}</link>'
                   f'<guid isPermaLink="true">{html.escape(it["url"])}</guid>'
                   f'<description>{html.escape(it.get("summary","") + " Why it matters: " + it.get("why",""))}</description></item>')
    out.append('</channel></rss>')
    return "\n".join(out)

def main():
    since = int((NOW - timedelta(hours=40)).timestamp())
    issues_path = os.path.join(DATA, "issues.json")
    issues = json.load(open(issues_path, encoding="utf-8")) if os.path.exists(issues_path) else []
    today_str = NOW.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    if any(x["date"] == today_str for x in issues) and not os.environ.get("FORCE_BRIEF"):
        print("today's issue already exists; skipping (set FORCE_BRIEF=1 to regenerate)", file=sys.stderr); return 0
    seen_urls = {it.get("url") for x in issues for it in x.get("items", [])}
    hn = fetch_hn(since); ax = fetch_arxiv(since)
    print(f"fetched hn={len(hn)} arxiv={len(ax)}", file=sys.stderr)
    hn = [x for x in hn if x["url"] not in seen_urls]
    ax = [x for x in ax if x["url"] not in seen_urls]
    cands = [c for c in pick_candidates(hn, ax) if c["url"] not in seen_urls]
    if not cands:
        print("no new candidates", file=sys.stderr); return 0
    try:
        items = call_ai(cands)
        if len(items) < 3: raise ValueError(f"too few items {len(items)}")
        print(f"ai selected {len(items)}", file=sys.stderr)
    except Exception as err:
        print("ai fail -> fallback:", err, file=sys.stderr)
        today_tmp = NOW.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
        if any(x["date"] == today_tmp for x in issues):
            print("keeping existing issue for today", file=sys.stderr); return 0
        items = fallback(cands)
    date_str = NOW.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    for it in items: it["_date"] = date_str
    issues = [x for x in issues if x["date"] != date_str]
    issues.insert(0, {"date": date_str, "items": items})
    json.dump(issues, open(issues_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(os.path.join(DOCS, "style.css"), "w").write(STYLE)
    body = issue_body(date_str, items)
    open(os.path.join(DOCS, f"{date_str}.html"), "w", encoding="utf-8").write(page(f"Agent Brief — {date_str}", body, date_str, "Five concrete things for people building LLM agents."))
    idx_body = body
    open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8").write(page("Agent Brief", idx_body, date_str, "Five concrete things for people building LLM agents."))
    arch = "<h1>Archive</h1>" + "".join(f'<p><a href="{e(x["date"])}.html">{e(x["date"])}</a> — {len(x["items"])} items</p>' for x in issues)
    open(os.path.join(DOCS, "archive.html"), "w", encoding="utf-8").write(page("Agent Brief — Archive", arch, date_str, "Archive"))
    open(os.path.join(DOCS, "feed.xml"), "w", encoding="utf-8").write(rss(issues))
    print("published", date_str, "items", len(items))
    return 0

if __name__ == "__main__":
    sys.exit(main())
