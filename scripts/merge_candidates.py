"""Stage: merge parallel-agent candidate lists + dedup.

The search stage fans out N subagents, each writing a candidate list (same schema
as candidates.json) to plan/incoming/. This script merges them, removes exact and
fuzzy-duplicate titles (Jaccard on token sets), cross-checks against an optional
already-collected list (e.g. the current candidates.json when *extending* a repo),
and writes a single deduped plan/candidates.merged.json plus a human-readable
plan/merge_report.md that tags every entry NEW / DUP-INTERNAL / DUP-EXISTING.

Reads:  plan/incoming/*.json   (one file per search agent)
        plan/candidates.json    (optional baseline to dedup against; --baseline)
Writes: plan/candidates.merged.json
        plan/merge_report.md

Usage:
    python scripts/merge_candidates.py --repo /path [--incoming plan/incoming]
        [--baseline candidates.json] [--threshold 0.85]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    dump_json, load_candidates, load_json, norm_title, plan_dir,
    resolve_repo, tokenize, jaccard,
)


def fuzzy_dup(item: dict, pool: list[dict], threshold: float) -> dict | None:
    """Return the first pool entry whose title is a near-duplicate of ``item``."""
    it_norm = norm_title(item["title"])
    it_toks = tokenize(item["title"])
    for other in pool:
        if norm_title(other["title"]) == it_norm:
            return other
        if jaccard(it_toks, tokenize(other["title"])) >= threshold:
            return other
    return None


def merge_fields(keep: dict, extra: dict) -> None:
    """Fill missing arxiv_id/doi/url/marker on ``keep`` from a duplicate ``extra``."""
    for k in ("arxiv_id", "doi", "url", "marker", "note"):
        if not keep.get(k) and extra.get(k):
            keep[k] = extra[k]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=None)
    ap.add_argument("--incoming", default="plan/incoming",
                    help="Directory of per-agent candidate JSON files.")
    ap.add_argument("--baseline", default=None,
                    help="Existing candidates file to dedup against (when extending).")
    ap.add_argument("--threshold", type=float, default=0.85)
    ap.add_argument("--out", default="candidates.merged.json")
    args = ap.parse_args()

    root = resolve_repo(args.repo)
    inc_dir = (root / args.incoming) if not Path(args.incoming).is_absolute() else Path(args.incoming)
    files = sorted(inc_dir.glob("*.json"))
    if not files:
        print(f"No candidate files in {inc_dir}. Have the search agents written there?",
              file=sys.stderr)
        sys.exit(1)

    baseline = load_candidates(root, args.baseline) if args.baseline else []

    kept: list[dict] = []
    report: list[str] = ["# Merge report\n",
                         f"Incoming files: {', '.join(f.name for f in files)}\n",
                         f"Baseline entries: {len(baseline)}\n",
                         "Tag legend: NEW / DUP-INTERNAL / DUP-EXISTING\n"]
    n_new = n_int = n_ext = 0

    for f in files:
        items = load_json(f, default=[]) or []
        for it in items:
            if not it.get("title") or not it.get("cat"):
                continue
            # 1. dup against the already-collected baseline
            base_hit = fuzzy_dup(it, baseline, args.threshold)
            if base_hit:
                n_ext += 1
                report.append(f"- [DUP-EXISTING] {it['title'][:80]}  (~ {base_hit['title'][:50]})")
                continue
            # 2. dup against what we've kept so far this run
            kept_hit = fuzzy_dup(it, kept, args.threshold)
            if kept_hit:
                merge_fields(kept_hit, it)
                n_int += 1
                report.append(f"- [DUP-INTERNAL] {it['title'][:80]}")
                continue
            kept.append(it)
            n_new += 1
            report.append(f"- [NEW] ({it.get('venue')} {it.get('year')}) {it['title'][:80]}")

    dump_json(plan_dir(root) / args.out, kept)
    (plan_dir(root) / "merge_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"[merge] NEW={n_new} DUP-INTERNAL={n_int} DUP-EXISTING={n_ext}")
    print(f"[merge] {len(kept)} unique -> plan/{args.out}")
    print(f"[merge] detail -> plan/merge_report.md")


if __name__ == "__main__":
    main()
