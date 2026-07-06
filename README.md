# paper-repo-builder

> Turn a research topic into a curated, downloaded, verified, README-indexed paper repository — with parallel search agents, browser-login PDF downloads (ACM / IEEE / Springer / Elsevier), multi-round metadata verification, and optional Zotero sync.

`paper-repo-builder` is a [Claude](https://claude.com/claude-code) **skill**. Point it at a topic — a natural-language description, a seed paper, or an existing repo to extend — and it builds a classified literature library: a `paper/` tree of PDFs, a `plan/` of working artifacts, and a single git-tracked `README.md` index.

The whole pipeline is **config-driven**: one `plan/taxonomy.json` (category tree + on-disk dirs + venue tiers + repo metadata) and one `plan/candidates.json` (the paper list) drive every script, so the same code works for any field.

---

## What it does

```
0. Scaffold   → taxonomy.json + repo skeleton
1. Search     → parallel agents propose candidates   ┐ fan-out
2. Merge      → dedup into candidates.json
3. Verify(md) → anti-hallucination on metadata (arXiv API + doi.org)
4. Download   → open-access parallel, then browser-login paywalled
5. Verify(pdf)→ confirm each PDF matches its metadata
6. README     → classified index + venue matrix   [+ optional Zotero]
```

- **Parallel search.** Fans out one subagent per taxonomy lane; a merge step dedups (Jaccard on title tokens) across all of them.
- **Anti-hallucination.** Every arXiv id is resolved against the arXiv API and every DOI against doi.org before download — fabricated citations are flagged, not silently trusted.
- **Bulk PDF download, including paywalled.** Open-access sources (arXiv / direct PDF / Unpaywall) are fetched in parallel; paywalled ACM / IEEE / Springer / Elsevier / Wiley papers are fetched through **your own logged-in browser** (institutional subscription) — see below.
- **Post-download integrity.** Each PDF's first pages are checked so a served error page or wrong file never masquerades as the paper.
- **Classified README.** Reading-marker legend (A/B/C + difficulty), one section per category, and a Category × Venue-tier (CCF) matrix — regenerable any time from `candidates.json`.
- **Optional Zotero sync.** Mirror the taxonomy into a Zotero collection tree.

---

## Requirements

- **Python 3.9+** with `requests` (always needed).
- **Playwright + real Google Chrome** for the browser-login download stage:
  ```bash
  pip install playwright
  # uses your installed Google Chrome (channel="chrome"), not bundled Chromium
  ```
- **`pdftotext`** (from Poppler) for PDF verification: `brew install poppler` (macOS) / `apt install poppler-utils` (Linux).
- Running as a Claude skill: [Claude Code](https://claude.com/claude-code) or any client that loads skills. You can also run the scripts standalone (see below).

---

## Install as a Claude skill

Clone into your skills directory (Claude Code discovers skills under `~/.claude/skills/` or a configured skills path):

```bash
git clone https://github.com/Lapulatos/paper-repo-builder.git ~/.claude/skills/paper-repo-builder
```

Then just ask Claude things like *“build a paper library on retrieval-augmented generation”*, *“download these paywalled papers”*, or *“check my citation list for hallucinations”* — the skill triggers on those intents.

---

## Quick start (standalone scripts)

Every script takes `--repo <REPO>` (defaults to the current directory). Substitute the clone path for `$SKILL`.

```bash
SKILL=~/.claude/skills/paper-repo-builder
REPO=~/Documents/Papers/MyTopic
mkdir -p "$REPO/plan/incoming" "$REPO/paper"

# 0. Author plan/taxonomy.json from the template, then validate
cp "$SKILL/assets/taxonomy.template.json" "$REPO/plan/taxonomy.json"   # edit it
python "$SKILL/scripts/validate_repo.py" --repo "$REPO"

# 1. Search: have agents write plan/incoming/<lane>.json (see references/search-agent-brief.md)
# 2. Merge + dedup
python "$SKILL/scripts/merge_candidates.py" --repo "$REPO"
cp "$REPO/plan/candidates.merged.json" "$REPO/plan/candidates.json"

# 3. Verify metadata (kills hallucinated entries before downloading)
python "$SKILL/scripts/verify.py" metadata --repo "$REPO"

# 4. Download — open access first (parallel)
python "$SKILL/scripts/download.py" --repo "$REPO" --workers 6

# 5. Verify the PDFs that landed
python "$SKILL/scripts/verify.py" pdf --repo "$REPO"

# 6. Generate the README index
python "$SKILL/scripts/gen_readme.py" --repo "$REPO"
```

`validate_repo.py` rejects taxonomy directories that are absolute paths or escape
`$REPO/paper/`. `gen_readme.py` refuses to overwrite an existing non-generated
`README.md` unless you pass `--force`.

---

## Automated PDF download (including paywalled)

Downloading happens in two passes.

### Pass 1 — open access (no login)

```bash
python "$SKILL/scripts/download.py" --repo "$REPO" --workers 6 --email you@institution.edu
```

Fetches arXiv, direct-PDF URLs, and Unpaywall's best OA copy by DOI, in parallel, into `paper/<dir>/<Venue>'<Year> - <Title>.pdf`. Anything paywalled is written to `plan/manual_download.md` and marked `failed` in `plan/download_report.json` for pass 2.

For safety, automated candidate URLs must be public `http`/`https` URLs. Localhost,
private IP ranges, and non-web schemes are skipped.

### Pass 2 — paywalled, via your logged-in browser

This reuses the access **you already have** through your institution — it never bypasses a paywall. Two safe browser sources.

> ⚠️ **Never point automation at your everyday Chrome profile.** When Playwright launches Chrome on your normal `Default` profile, Chrome rewrites that profile's `Preferences` in automation mode — **disabling your extensions and dropping your open tabs / session**. Earlier versions of this tool had a `--use-chrome` option that did exactly this; it has been **removed**. Use one of the isolated sources below.

**Skill-local profile (recommended, fully isolated)** — a dedicated profile under the repo's `plan/`, never touching your real Chrome. Sign in once:

```bash
python "$SKILL/scripts/browser_download.py" --repo "$REPO" --login     # sign in per publisher
python "$SKILL/scripts/browser_download.py" --repo "$REPO" --download  # reuse those cookies
```

If a publisher repeatedly shows security verification in the automated login
window, use manual login. It opens normal Chrome with the same isolated profile,
then the download stage reuses those cookies:

```bash
python "$SKILL/scripts/browser_download.py" --repo "$REPO" --manual-login
python "$SKILL/scripts/browser_download.py" --repo "$REPO" --download
```

**Attach to a Chrome you started yourself (`--cdp`)** — you launch Chrome with a debug port using a **separate** profile dir; the script uses that browser session but does not close it or launch a profile itself:

```bash
# macOS example — note the dedicated --user-data-dir, NOT your normal profile
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
    --remote-debugging-port=9222 --user-data-dir="$HOME/chrome-papers-profile" &
python "$SKILL/scripts/browser_download.py" --repo "$REPO" --cdp http://127.0.0.1:9222 --download
```

> Chrome 136+ blocks remote debugging on the default profile for security, which is why the example above uses a separate `--user-data-dir`. Sign in to the publishers once in that window; its logins persist in that dir for reuse.

Per-publisher PDF strategies cover ACM, IEEE, Springer, ScienceDirect, Wiley, and a generic `citation_pdf_url` fallback. Every fetch validates the `%PDF-` magic bytes, so an HTML paywall page is never saved as a PDF. Full details and troubleshooting: [`references/publisher-download.md`](references/publisher-download.md).

**Ethics:** only download what your subscription entitles you to, at a polite rate, for personal research — the same access a human gets clicking “Download PDF” while logged in, just batched.

---

## Zotero sync (optional)

Mirror the repo's taxonomy into a Zotero collection tree and file every candidate into its category. Credentials come from the **environment — never hard-coded**:

```bash
export ZOTERO_API_KEY=...        # zotero.org/settings/keys (needs write access)
export ZOTERO_LIBRARY_ID=...     # your user id, or a group id
export ZOTERO_LIBRARY_TYPE=users # or "groups"

python "$SKILL/scripts/zotero_sync.py" collections --repo "$REPO"  # parent + per-category sub-collections
python "$SKILL/scripts/zotero_sync.py" items       --repo "$REPO"  # one item per candidate, filed + tagged
```

Items are typed `preprint` for arXiv entries and `conferencePaper` otherwise, tagged `cat:<key>` and `venue:<venue>`, and submitted in batches of 50 (the Zotero API limit). More: [`references/zotero-sync.md`](references/zotero-sync.md).

---

## Repository layout

```
paper-repo-builder/
├── SKILL.md                     # skill definition + full 6-stage workflow
├── scripts/
│   ├── common.py                # shared config/schema/similarity helpers
│   ├── validate_repo.py         # pre-flight taxonomy + candidates check
│   ├── merge_candidates.py      # merge parallel-agent lists, fuzzy dedup
│   ├── verify.py                # metadata (anti-hallucination) + pdf integrity
│   ├── download.py              # open-access parallel download
│   ├── browser_download.py      # paywalled download via logged-in browser
│   ├── gen_readme.py            # classified README + venue matrix
│   └── zotero_sync.py           # optional Zotero collection/item sync
├── references/                  # deep-dive docs (loaded by the skill as needed)
│   ├── taxonomy-schema.md
│   ├── candidate-schema.md
│   ├── search-agent-brief.md
│   ├── publisher-download.md
│   ├── verification.md
│   └── zotero-sync.md
└── assets/
    ├── taxonomy.template.json   # starting point for plan/taxonomy.json
    └── gitignore.template       # repo .gitignore (tracks README.md only)
```

Only a paper repo's `README.md` is meant to be git-tracked; PDFs and `plan/` artifacts stay local and regenerate from `candidates.json` + these scripts.

---

## License

MIT — see [LICENSE](LICENSE).
