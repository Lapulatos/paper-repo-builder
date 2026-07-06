# taxonomy.json — schema reference

`plan/taxonomy.json` is the single source of truth for a paper repo's structure.
Every script reads it. Copy `assets/taxonomy.template.json` and edit.

## Top-level fields

| Field | Type | Purpose |
|---|---|---|
| `title` | string | README H1 and default Zotero collection name. |
| `overview` | string | One paragraph under the title (focus + anchor). |
| `anchor` | string | Optional anchoring paper/project; shown in the Source footer. |
| `contact_email` | string | Email for the Unpaywall API (OA download). |
| `git_remote` | string | Optional git mirror URL for the footer. |
| `zotero_collection` | string | Optional Zotero collection name / tag namespace. |
| `preprint_venues` | string[] | Venues bucketed as `Preprint` in the matrix (e.g. `arXiv`). |
| `venue_tiers` | object | Tier name → list of venue tokens. Order = matrix column order. |
| `categories` | object | The category tree (see below). |
| `new_directions` | string[] | Optional; rendered as a numbered list at the README end. |

## `categories`

An **ordered** map. Keys are taxonomy ids; iteration order sets README order.

- **Top-level** keys have no dot: `"A"`, `"B"`, … Each needs a `title`
  (e.g. `"A. Meta Resources"`) and an optional `desc` (italic blurb under the
  header). They usually hold no papers directly.
- **Leaf / sub** keys use a dot: `"A.01"`, `"B.02"`, … Each needs a `title`
  (e.g. `"01. Survey / Review / Tutorial"`) and a `dir` — the folder under
  `paper/` where its PDFs land (e.g. `"A. Meta Resources/01-Survey"`).
  `dir` must be a relative path under `paper/`; absolute paths and `..` traversal
  that escapes `paper/` are rejected by `validate_repo.py` and the download scripts.

Deeper nesting is allowed (`"05.02"`, `"05.02.01"`); grouping is always by the
segment before the first dot. A candidate's `cat` must equal a declared key (leaf
preferred). Unknown cats still render (at the end) and download into a folder named
after the key, but `validate_repo.py` will flag them.

### Example

```json
{
  "categories": {
    "A":    {"title": "A. Meta Resources", "desc": "Surveys, tutorials."},
    "A.01": {"title": "01. Survey / Review / Tutorial",
             "dir": "A. Meta Resources/01-Survey"},
    "D":    {"title": "D. Model Checking & Verification",
             "desc": "SMC / POR / SMT-BMC / deductive."},
    "D.05": {"title": "05. Stateless Model Checking & POR",
             "dir": "D. Model Checking/05-SMC-POR"}
  }
}
```

## Venue tiers

`venue_tiers` drives the Category × Venue-tier matrix. Provide the tiers you care
about (commonly `CCF-A`, `CCF-B`); any venue in `preprint_venues` becomes
`Preprint`, and everything unmapped becomes `Other`, so every row balances. Use the
CCF software-engineering / security / AI catalog as a starting point (see the
reference repos' `gen_readme.py` for a worked venue list).

## Design tips

- Let the **anchor paper or the topic's natural sub-areas** dictate the tree; don't
  force a generic taxonomy. 6–12 top-level categories is typical.
- Keep leaf `dir` names filesystem-clean (they become real folders).
- Re-run `validate_repo.py` after every taxonomy edit.
