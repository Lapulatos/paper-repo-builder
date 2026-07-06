# Verification (multi-round metadata & PDF checks)

Two independent checks catch the two failure modes of an LLM-assembled paper list.
Run them at different points in the pipeline; re-run after any manual edit.

## Round 1 — metadata (before download)

```
python scripts/verify.py metadata --repo <REPO> [--workers 8]
```

Purpose: **anti-hallucination.** For every candidate:

- `arxiv_id` → resolve via `export.arxiv.org/api/query`; the returned title must
  fuzzily match the recorded title (prefix containment or Jaccard ≥ 0.6). A missing
  id → `arxiv_not_found`; a wrong title → `arxiv_title_mismatch`.
- `doi` → GET `doi.org/<doi>`; a 4xx/5xx → `doi_unreachable`.
- no `arxiv_id`/`doi`/`url` → `no_locator` (can't be downloaded or linked).

Output: `plan/verify_metadata_report.json`, each entry `OK` or `SUSPECT` with an
`issues` list (and `arxiv_got` when the title differs). **Fix or drop every SUSPECT
before downloading** — a fabricated id wastes a download slot and pollutes the README.

## Round 2 — PDF integrity (after download)

```
python scripts/verify.py pdf --repo <REPO> [--workers 8]
```

Purpose: confirm each downloaded file **is the paper it claims to be.** For every
PDF under `paper/`:

- match it to a candidate by filename (`Venue'Year - Title`) via title-token Jaccard,
- extract the first two pages with `pdftotext`,
- require the recorded **title tokens to be covered** by the text (coverage ≥ 0.6 —
  i.e. most of the title's words appear on the page) and the year to appear.

Coverage (fraction of title tokens present), not symmetric Jaccard: a title page has
hundreds of tokens, so Jaccard would be diluted to near-zero even for a perfect match.
LaTeX small-caps titles can still under-count (`pdftotext` splits letters) — treat a
0.5–0.6 coverage as a likely false positive worth an eyeball, not an auto-reject.

Output: `plan/verify_pdf_report.json` with `OK` / `MISMATCH` / `extract_err` /
`html_not_pdf`, plus `orphans` (PDFs with no matching candidate). Typical fixes:

| Flag | Cause | Fix |
|---|---|---|
| `MISMATCH` (title) | wrong PDF downloaded, or messy first page | re-download; if the paper is genuinely formatted oddly, verify by hand |
| `MISMATCH` (year) | preprint vs published year differs | correct `year` in `candidates.json` |
| `html_not_pdf` | a paywall/error page saved as PDF | re-run the browser stage for that entry |
| `extract_err` | `pdftotext` missing | `brew install poppler` |
| `orphan` | file not in `candidates.json` | add the candidate or remove the file |

Re-run until the report is clean, then regenerate the README so it reflects only
verified papers.

## Why two rounds

Metadata verification is cheap and kills fabrications *before* you spend download
bandwidth. PDF verification is the ground-truth check that what landed on disk is
real. Neither subsumes the other: a real DOI can still download the wrong file, and
a correct file can carry a mistyped year. Running both — and again after edits — is
what "multi-round automated cross-checking" means here.
