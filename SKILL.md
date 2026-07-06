---
name: paper-repo-builder
description: >-
  Build and maintain a curated academic paper repository for any research topic —
  from a natural-language description, a seed/reference paper, or an existing repo
  to extend. Use this whenever the user wants to collect literature on a topic,
  survey top-venue / preprint papers, download paper PDFs in bulk (including
  paywalled ACM / IEEE / Springer / Elsevier papers via browser login), verify
  paper metadata (author / year / venue / link / category), or generate and update
  a classified README index of a paper collection. Trigger on requests like
  "collect papers on X", "build a paper library for Y", "find and download recent
  papers about Z", "download these paywalled papers", "check my citation list for
  hallucinations", "organize my papers into a README", or "add new papers to this
  repo and refresh the README". Fans out parallel search/verification subagents and
  supports optional Zotero sync.
---

# Paper Repo Builder

Turn a research topic into a **curated, downloaded, verified, README-indexed paper
repository** — the same layout used by the reference repos (`ConcurrencyPaper`,
`LLMCodeSelection`, `SoftwareVulnerabilityDetection`): a classified `paper/` tree of
PDFs, a `plan/` directory of working artifacts, and a single git-tracked `README.md`.

The whole pipeline is **config-driven**: one `plan/taxonomy.json` defines the
category tree, on-disk directory map, venue tiers, and repo metadata; one
`plan/candidates.json` is the canonical paper list. Every script reads those two
files, so the same code works for any topic. Only `README.md` is meant to be
git-tracked; PDFs and `plan/` artifacts stay local and are regenerable.

## When to use

- **New topic** — user gives a description ("concurrency verification under weak
  memory"), or a seed/reference paper, and wants a fresh collection.
- **Extend** — user points at an existing repo and wants new papers added and the
  README refreshed without duplicating what's there.
- **Just download** — user has a list (or an existing `candidates.json`) and wants
  the PDFs, including paywalled ones through their institutional login.
- **Just verify** — user wants a citation/metadata list checked for hallucinations
  or wants downloaded PDFs confirmed against their metadata.

## The pipeline (6 stages)

Announce the stage list, then work through it. Stages 1–2 and 4 fan out parallel
subagents; the rest are single scripts. `<REPO>` is the repository root; pass it as
`--repo <REPO>` to every script (default is the current directory).

```
0. Scaffold   → taxonomy.json + repo skeleton
1. Search     → parallel agents propose candidates  ┐ fan-out
2. Merge      → dedup into candidates.json
3. Verify(md) → anti-hallucination on metadata
4. Download   → OA parallel, then browser-login paywalled  ┐ fan-out (search)
5. Verify(pdf)→ confirm PDFs match metadata
6. README     → classified index + venue matrix   [+ optional Zotero]
```

Scripts live in `scripts/`; reference `${SKILL_DIR}` = this skill's directory.
Substitute the real absolute path (this skill at
`/Users/sujie/Documents/Skills/paper-repo-builder`) when running commands.

### Stage 0 — Scaffold the repo

1. Decide `<REPO>`. For a new topic, create `<REPO>/plan/` and `<REPO>/paper/`.
2. Draft `plan/taxonomy.json` from `assets/taxonomy.template.json`. This is the
   most important design step — the category tree defines everything downstream.
   - Derive 6–12 top-level categories (letters `A`, `B`, …) and their
     sub-categories (`A.01`, `B.02`, …) from the topic. Study how the reference
     repos split their fields; mirror that granularity.
   - Give every **leaf** category a `dir` (its folder under `paper/`).
   - Fill `venue_tiers` (CCF-A / CCF-B or your own tiers), `preprint_venues`,
     `title`, `overview`, and `contact_email`.
   - See `references/taxonomy-schema.md` for the full field reference.
3. Validate early and often: `python ${SKILL_DIR}/scripts/validate_repo.py --repo <REPO>`.
   Validation rejects taxonomy `dir` values that are absolute paths or escape
   `<REPO>/paper/`.

For **extend** mode, read the existing `README.md` and `plan/candidates.json` first
so you reuse the current taxonomy and dedup against what's already collected.

### Stage 1 — Search (parallel fan-out)

Split the topic into **N independent search lanes** (by sub-area, method family, or
venue cluster — one lane per group of related categories) and dispatch one subagent
per lane **in the same turn** so they run concurrently. Give each agent:

- its slice of the taxonomy (which `cat` keys it owns),
- the quality bar: **published or peer-reviewed top-venue papers are the center of
  gravity**; high-quality preprints (arXiv) are welcome but mark them as such,
- the output contract: write a JSON array of candidate objects to
  `<REPO>/plan/incoming/<lane>.json`, schema per `references/candidate-schema.md`
  (`cat`, `title`, `venue`, `year`, and whatever of `arxiv_id` / `doi` / `url` it
  can find — a locator is required for download).

Tell agents to prefer real venue names and real DOIs/arXiv ids, and to **never
invent** identifiers — stage 3 will catch fabrications, but clean input saves work.
Use web search / the user's reference manager as available.

See `references/search-agent-brief.md` for a ready-to-paste subagent brief.

### Stage 2 — Merge + dedup

```
python ${SKILL_DIR}/scripts/merge_candidates.py --repo <REPO> \
    [--baseline candidates.json]   # extend mode: dedup against existing
```

Fuzzy-dedups (Jaccard ≥ 0.85 on title tokens) across all `plan/incoming/*.json`,
tags each entry NEW / DUP-INTERNAL / DUP-EXISTING in `plan/merge_report.md`, and
writes `plan/candidates.merged.json`. Review the report, then promote it:
`cp <REPO>/plan/candidates.merged.json <REPO>/plan/candidates.json` (for extend
mode, append the NEW entries to the existing `candidates.json` instead).

### Stage 3 — Verify metadata (anti-hallucination)

```
python ${SKILL_DIR}/scripts/verify.py metadata --repo <REPO>
```

Resolves every arXiv id against the arXiv API (title must match) and checks every
DOI against doi.org. Entries flagged `SUSPECT` in `plan/verify_metadata_report.json`
are likely hallucinated or mis-recorded — fix or drop them **before** downloading.
This is the first of the multi-round checks; run it again after any manual edit.

### Stage 4 — Download (parallel OA, then browser login)

Two passes. First, open-access in parallel:

```
python ${SKILL_DIR}/scripts/download.py --repo <REPO> [--workers 6]
```

Fetches arXiv / direct-PDF / Unpaywall-by-DOI concurrently into
`paper/<dir>/<Venue>'<Year> - <Title>.pdf`, and lists everything paywalled in
`plan/manual_download.md` + as `status:"failed"` in `plan/download_report.json`.
Automated candidate URLs must be public `http`/`https` URLs; localhost, private
IP ranges, and non-web schemes are skipped.

Then the **paywalled pass via the user's browser login** (the core capability).

⚠️ **Never launch this against the user's everyday Chrome profile.** Doing so makes
Chrome rewrite that profile's Preferences in automation mode and wipes the user's
extensions and open session. Only two safe sources exist; default is an isolated
skill-local profile the user logs into once:

```
python ${SKILL_DIR}/scripts/browser_download.py --repo <REPO> --login     # sign in per publisher
python ${SKILL_DIR}/scripts/browser_download.py --repo <REPO> --download  # reuse those cookies
```

If a publisher blocks the Playwright-opened login page with security verification,
use manual login instead. This opens normal Chrome with the same isolated profile,
without Playwright controlling the login pages:

```
python ${SKILL_DIR}/scripts/browser_download.py --repo <REPO> --manual-login
python ${SKILL_DIR}/scripts/browser_download.py --repo <REPO> --download
```

Alternative: `--cdp http://127.0.0.1:9222` attaches to a Chrome the **user** started
themselves with `--remote-debugging-port=9222` **and a dedicated `--user-data-dir`**
(not their normal profile); the script uses that browser session but does not close
it or launch a profile itself.

```
python ${SKILL_DIR}/scripts/browser_download.py --repo <REPO> --cdp http://127.0.0.1:9222 --download
```

This drives real Google Chrome with per-publisher PDF strategies for ACM / IEEE /
Springer / ScienceDirect / Wiley / generic. It needs a visible browser and a human
login, so run it on the user's machine — **do not** try to automate the login itself,
and **never** point it at their daily profile. See `references/publisher-download.md`
for browser-source options and troubleshooting.

### Stage 5 — Verify PDFs (post-download integrity)

```
python ${SKILL_DIR}/scripts/verify.py pdf --repo <REPO>
```

Extracts the first two pages of each downloaded PDF and confirms the recorded title
and year actually appear — catching wrong files, served error pages, and truncated
downloads. Fix anything flagged `MISMATCH` / `orphan` in `plan/verify_pdf_report.json`
(usually a re-download or a metadata correction), then re-run until clean. Both
verification rounds are detailed in `references/verification.md`.

### Stage 6 — Generate/refresh README (+ optional Zotero)

```
python ${SKILL_DIR}/scripts/gen_readme.py --repo <REPO>
```

Writes `README.md`: title + overview, reading-marker legend, one section per
category with linked entries, and a Category × Venue-tier matrix. Re-run any time
`candidates.json` changes — it is fully regenerable. If an existing README does
not contain this skill's generated marker, the script refuses to overwrite it; pass
`--force` only after reviewing the target repo.

**Optional Zotero sync** — only when the user asks and has set `ZOTERO_API_KEY` and
`ZOTERO_LIBRARY_ID` in the environment:

```
python ${SKILL_DIR}/scripts/zotero_sync.py collections --repo <REPO>
python ${SKILL_DIR}/scripts/zotero_sync.py items       --repo <REPO>
```

Mirrors the taxonomy as a Zotero collection tree and files each candidate into its
category. See `references/zotero-sync.md`. Never hard-code credentials.

## Parallelism guidance

- **Search (stage 1)** and **paywalled discovery** benefit most from fan-out. One
  subagent per taxonomy lane, dispatched in a single turn. Merge is the barrier.
- Downloads are already internally parallel (OA via a thread pool; browser stage is
  intentionally serial to respect one login session and publisher rate limits).
- If the user opts into heavier orchestration, the same stage graph maps onto a
  pipeline: `search-lane → verify-metadata → download` per lane, with merge as the
  only cross-lane barrier. Keep the human in the loop between search and download.

## House rules (match the reference repos)

- **Quality center**: published / peer-reviewed top-venue papers first; preprints
  allowed but clearly a preprint venue. Prefer OA links (arXiv > DOI > URL).
- **Filenames**: `<Venue>'<Year> - <Title>.pdf`, sanitized, byte-budgeted.
- **Git hygiene**: track `README.md` only. Keep `paper/`, `plan/`, notes local; they
  regenerate from `candidates.json` + these scripts. Drop `assets/gitignore.template`
  in as the repo's `.gitignore`.
- **Report faithfully**: after each stage, state counts (downloaded / failed /
  suspect / mismatch) and the exact output paths. Don't claim a clean run without
  reading the report.

## Dependencies

- Python 3.9+, `requests` (always). `playwright` + `playwright install chrome` for
  the browser stage. `pdftotext` (`brew install poppler`) for PDF verification.
- Install on demand; each script prints the exact command if a dep is missing.
