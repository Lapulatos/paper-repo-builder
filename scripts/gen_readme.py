"""Stage: generate README.md from candidates + taxonomy.

Reproduces the house style shared by the reference repos:
  - "Papers" title + optional overview/anchor blurb
  - Reading-marker legend (A/B/C foundational-ness, 1..3 difficulty)
  - One section per top-level category, entries as
        - <marker?> [Title (Venue Year)](best-link)
    grouped by sub-category, sorted by (venue, year, title)
  - A Category x Venue-tier matrix (CCF-A / CCF-B / Preprint / Other by default,
    tier names come from taxonomy.venue_tiers)
  - Optional new-research-directions block if taxonomy.new_directions is set
  - A source/mirroring footer

Everything the generator needs is in plan/taxonomy.json, so the same script emits
a correct README for any topic. Only README.md is meant to be git-tracked; PDFs
and plan artifacts stay local and regenerable.

Reads:  plan/taxonomy.json, plan/candidates.json (or --candidates)
Writes: README.md

Usage:
    python scripts/gen_readme.py --repo /path [--candidates candidates.json] [--force]
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    link_for, load_candidates, load_taxonomy, resolve_repo, venue_tier,
)

GENERATED_MARKER = "local and regenerable from `plan/candidates.json` + the skill scripts"


def top_level(cat_key: str) -> str:
    """'05.02' -> '05'. Top-level grouping is the segment before the first dot."""
    return str(cat_key).split(".")[0]


def marker_prefix(item: dict) -> str:
    m = item.get("marker")
    return f"{m} " if m else ""


def entry_line(item: dict) -> str:
    url = link_for(item)
    label = f"{item['title']} ({item.get('venue', '?')} {item.get('year', '?')})"
    body = f"[{label}]({url})" if url else label
    return f"  - {marker_prefix(item)}{body}"


def render_sections(tax: dict, cands: list[dict]) -> list[str]:
    cats = tax.get("categories", {})
    # group candidates by exact cat key
    by_key: dict[str, list] = defaultdict(list)
    for c in cands:
        by_key[str(c["cat"])].append(c)
    for lst in by_key.values():
        lst.sort(key=lambda x: (str(x.get("venue", "")), x.get("year", 0), x["title"]))

    # taxonomy defines display order + titles; iterate in taxonomy key order
    ordered_keys = list(cats.keys())
    # any candidate cat not declared in taxonomy still gets shown at the end
    for k in by_key:
        if k not in ordered_keys:
            ordered_keys.append(k)

    out: list[str] = []
    seen_top: set[str] = set()
    for key in ordered_keys:
        info = cats.get(key, {})
        top = top_level(key)
        # emit a top-level header the first time we see it (if declared)
        if top not in seen_top and top in cats:
            tinfo = cats[top]
            out.append(f"## {tinfo.get('title', top)}\n")
            if tinfo.get("desc"):
                out.append(f"_{tinfo['desc']}_\n")
            seen_top.add(top)
        # sub-category header (skip if this key *is* a top-level with its own papers)
        if "." in key or key not in seen_top:
            if info.get("title") and key != top:
                out.append(f"### {info['title']}\n")
            elif info.get("title") and key == top and by_key.get(key):
                # top-level that directly holds papers
                pass
        for it in by_key.get(key, []):
            out.append(entry_line(it))
        if by_key.get(key):
            out.append("")
    return out


def render_matrix(tax: dict, cands: list[dict]) -> list[str]:
    tiers = list(tax.get("venue_tiers", {}).keys()) + ["Preprint", "Other"]
    # de-dup while preserving order
    seen, tier_order = set(), []
    for t in tiers:
        if t not in seen:
            tier_order.append(t)
            seen.add(t)

    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for c in cands:
        counts[top_level(c["cat"])][venue_tier(tax, c.get("venue", ""))] += 1

    cats = tax.get("categories", {})
    tops = [k for k in cats if "." not in k] or sorted(counts.keys())

    out = ["## Category x Venue-tier Matrix\n",
           "| Category | " + " | ".join(tier_order) + " | Total |",
           "|---|" + "|".join(["---:"] * (len(tier_order) + 1)) + "|"]
    grand = {t: 0 for t in tier_order}
    g_total = 0
    for top in tops:
        title = cats.get(top, {}).get("title", top)
        row, cat_total = [title], 0
        for t in tier_order:
            n = counts[top].get(t, 0)
            row.append(str(n) if n else "")
            grand[t] += n
            cat_total += n
        row.append(f"**{cat_total}**")
        g_total += cat_total
        out.append("| " + " | ".join(row) + " |")
    last = ["**Total**"] + [f"**{grand[t]}**" for t in tier_order] + [f"**{g_total}**"]
    out.append("| " + " | ".join(last) + " |")
    out.append("")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=None)
    ap.add_argument("--candidates", default="candidates.json")
    ap.add_argument("--force", action="store_true",
                    help="Overwrite an existing README without the generated marker.")
    args = ap.parse_args()

    root = resolve_repo(args.repo)
    tax = load_taxonomy(root)
    cands = load_candidates(root, args.candidates)

    out: list[str] = []
    out.append(f"# {tax.get('title', 'Papers')}\n")
    if tax.get("overview"):
        out.append(tax["overview"] + "\n")
    out.append("-------------------\n")
    out.append("- Mark Meaning")
    out.append("  - **A**: foundational / core, read first;")
    out.append("  - **B**: derived / extended technique, read after foundations;")
    out.append("  - **C**: peripheral support or tool, skim briefly.")
    out.append("  - **1 -> 3**: reading difficulty (higher = harder).\n")
    out.append("-------------------\n")

    out += render_sections(tax, cands)

    out.append("---\n")
    out += render_matrix(tax, cands)

    directions = tax.get("new_directions") or []
    if directions:
        out.append("---\n")
        out.append("## Candidate New Research Directions\n")
        for i, d in enumerate(directions, 1):
            out.append(f"{i}. {d}")
        out.append("")

    out.append("---\n")
    out.append("## Source\n")
    if tax.get("anchor"):
        out.append(f"- Anchor: {tax['anchor']}")
    if tax.get("git_remote"):
        out.append(f"- Git mirror: <{tax['git_remote']}>")
    if tax.get("zotero_collection"):
        out.append(f"- Zotero collection: *{tax['zotero_collection']}*")
    out.append("- Only `README.md` is tracked in git; PDFs and plan artifacts are "
               "local and regenerable from `plan/candidates.json` + the skill scripts.\n")

    readme = root / "README.md"
    if readme.exists() and GENERATED_MARKER not in readme.read_text(encoding="utf-8") and not args.force:
        print(f"[readme] refusing to overwrite existing non-generated README: {readme}",
              file=sys.stderr)
        print("[readme] pass --force after reviewing the target repo.", file=sys.stderr)
        sys.exit(1)
    readme.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"[readme] wrote README.md ({len(cands)} papers, {len(out)} lines)")


if __name__ == "__main__":
    main()
