# Agent Brief

**Five concrete things for people building LLM agents. Evidence over hype. Daily, auto-edited.**

- Live: <https://doctoryi.github.io/agent-brief/>
- RSS: <https://doctoryi.github.io/agent-brief/feed.xml>
- Archive: <https://doctoryi.github.io/agent-brief/archive.html>

## How it works

1. Pulls the last ~40 hours of Hacker News stories (Algolia public API) around agent/LLM engineering keywords and recent arXiv cs.AI/cs.SE/cs.CL submissions.
2. Scores and dedupes candidates, then an editor model (Cloudflare Workers AI, `@cf/openai/gpt-oss-20b`) picks five items worth an engineer's time and writes a grounded 40–70 word summary plus a one-line "why it matters".
3. Renders static pages + RSS and pushes to GitHub Pages. A systemd timer runs the whole thing daily.

## Files

- `brief.py` — fetch → select → render
- `data/issues.json` — all published issues (machine readable)
- `docs/` — GitHub Pages output
- `publish.sh` — daily run: generate, commit, push

Sources are linked back to the original HN thread or arXiv paper. Summaries are model-written; verify before citing.
