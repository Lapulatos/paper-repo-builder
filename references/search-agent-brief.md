# Stage 1 search-agent brief (copy-paste)

Dispatch one subagent per taxonomy lane, **all in the same turn** so they run
concurrently. Fill the placeholders, then paste. Output contract and candidate
schema are in `candidate-schema.md`.

> You are a literature-search agent for a curated paper repository on **<TOPIC>**.
> Your lane covers these categories (taxonomy key → meaning):
> <PASTE the cat keys and titles this lane owns>.
>
> Find the strongest papers for these categories. **Center of gravity: published or
> peer-reviewed papers at top venues** (<list target venues, e.g. ICSE, FSE, OOPSLA,
> POPL, S&P, USENIX Security, NeurIPS, ICLR, ACL>). High-quality arXiv preprints are
> welcome but set `venue` to the preprint venue (e.g. `arXiv`). Cover roughly the
> last 5 years plus seminal older work.
>
> For each paper output a candidate object with `cat` (one of my keys), `title`,
> `venue` (short token), `year`, and at least one real locator (`arxiv_id`, `doi`,
> or direct `url`). Prefer real arXiv ids and DOIs; **do not invent identifiers** —
> a later stage verifies them against the arXiv API and doi.org. Add `authors` and a
> one-line `note` when easy.
>
> Write a JSON array of these objects to `<REPO>/plan/incoming/<LANE>.json` and
> return a one-line summary (count per category). Nothing else.

## Choosing lanes

- One lane per group of **related top-level categories**, or per method family /
  venue cluster — whatever gives each agent a coherent, non-overlapping slice.
- 3–8 lanes is typical. Overlap is fine; the merge stage dedups (Jaccard ≥ 0.85).
- Give lanes that own fast-moving areas (e.g. LLM methods) a tighter recency focus.

## After the agents return

1. `merge_candidates.py` → review `plan/merge_report.md`.
2. Promote `candidates.merged.json` → `candidates.json`.
3. `verify.py metadata` before downloading — kill hallucinated entries early.
