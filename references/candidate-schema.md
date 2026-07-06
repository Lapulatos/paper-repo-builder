# candidate schema + search-agent brief

## Candidate object

Each candidate in `plan/incoming/<lane>.json` and `plan/candidates.json` is:

```json
{
  "cat":      "D.05",            // required — a taxonomy key (leaf preferred)
  "title":    "Exact Paper Title",   // required
  "venue":    "OOPSLA",         // required — short venue token (matches venue_tiers)
  "year":     2024,             // required — integer
  "arxiv_id": "2412.16179",     // one locator required: arxiv_id / doi / url
  "doi":      "10.1145/3563292",
  "url":      "https://...",     // landing or direct-PDF page
  "marker":   "A2",             // optional — reading marker: A/B/C + difficulty 1..3
  "authors":  "First Author, Second Author",  // optional — used by Zotero sync
  "note":     "one-line why-it-matters"        // optional
}
```

Rules:
- **A locator is required for download.** Prefer `arxiv_id` (best OA), then `doi`,
  then a direct `url`. Include all you can find.
- Automated downloads only process public `http`/`https` URLs. Localhost, private IP
  ranges, and non-web schemes are skipped.
- `venue` should be the short token used in `venue_tiers` (e.g. `ICSE`, `S&P`,
  `arXiv`) — not the long conference name.
- Never invent `arxiv_id` / `doi`. Stage 3 verification resolves them against the
  arXiv API and doi.org and will flag fabrications as `SUSPECT`.
- `marker` is optional and used sparingly for high-priority reads (foundational
  `A`, derived `B`, peripheral `C`; number = reading difficulty 1–3).

## Copy-paste subagent brief (Stage 1 search lane)

> You are a literature-search agent for a curated paper repository on **<TOPIC>**.
> Your lane covers these categories (taxonomy keys → meaning):
> <PASTE the cat keys and titles this lane owns>.
>
> Find the strongest papers for these categories. **Center of gravity: published or
> peer-reviewed papers at top venues** (<list the target venues, e.g. ICSE, FSE,
> OOPSLA, S&P, USENIX Security, NeurIPS, ICLR>). High-quality arXiv preprints are
> welcome but set `venue` to the preprint venue (e.g. `arXiv`). Aim for coverage of
> the last ~5 years plus seminal older work.
>
> For each paper output a candidate object with `cat` (one of my keys), `title`,
> `venue` (short token), `year`, and at least one real locator (`arxiv_id`, `doi`,
> or direct `url`). Prefer arXiv ids and DOIs you can actually find; **do not invent
> identifiers**. Add `authors` and a one-line `note` when easy.
>
> Write a JSON array of these objects to `<REPO>/plan/incoming/<LANE>.json` and
> return a one-line summary (count per category). Nothing else.

Fill the placeholders per lane and dispatch all lanes in the same turn so they run
concurrently. The merge stage is the barrier that reconciles them.
