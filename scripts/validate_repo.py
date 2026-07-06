"""Stage: validate taxonomy + candidates consistency before running the pipeline.

Cheap pre-flight that catches the mistakes that otherwise surface late (a mis-typed
cat key, a candidate with no locator, a category with no on-disk dir). Run it after
the merge stage and again before README generation.

Checks:
  - taxonomy loads and has categories
  - every candidate has cat/title/venue/year
  - every candidate.cat exists in taxonomy.categories (or its top-level does)
  - every leaf category referenced by candidates has a "dir"
  - flags candidates with no arxiv_id/doi/url (nothing to link or download)

Exit code is non-zero if any hard error is found, so it can gate a script.

Usage:
    python scripts/validate_repo.py --repo /path [--candidates candidates.json]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_candidates, load_taxonomy, resolve_repo  # noqa: E402
from common import safe_paper_subdir  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=None)
    ap.add_argument("--candidates", default="candidates.json")
    args = ap.parse_args()

    root = resolve_repo(args.repo)
    tax = load_taxonomy(root)
    cats = tax.get("categories", {})
    cands = load_candidates(root, args.candidates)

    errors, warns = [], []
    if not cats:
        errors.append("taxonomy.categories is empty")
    for key, entry in cats.items():
        if entry.get("dir"):
            try:
                safe_paper_subdir(root, entry["dir"])
            except ValueError as e:
                errors.append(f"category '{key}' has unsafe dir: {e}")

    for i, c in enumerate(cands):
        for req in ("cat", "title", "venue", "year"):
            if c.get(req) in (None, ""):
                errors.append(f"candidate #{i} missing '{req}': {c.get('title', '?')[:50]}")
        cat = str(c.get("cat", ""))
        top = cat.split(".")[0]
        if cat and cat not in cats and top not in cats:
            errors.append(f"candidate #{i} unknown cat '{cat}': {c.get('title', '?')[:50]}")
        if not (c.get("arxiv_id") or c.get("doi") or c.get("url")):
            warns.append(f"candidate #{i} has no locator (arxiv/doi/url): {c.get('title', '?')[:50]}")

    # leaf categories referenced by candidates should have a dir
    used = {str(c.get("cat")) for c in cands}
    for k in used:
        entry = cats.get(k)
        if entry is not None and "." in k and not entry.get("dir"):
            warns.append(f"category '{k}' has no 'dir' (download will fall back to key)")

    print(f"[validate] {len(cands)} candidates, {len(cats)} categories")
    for w in warns:
        print(f"  WARN  {w}")
    for e in errors:
        print(f"  ERROR {e}")
    if errors:
        print(f"\n[validate] FAILED with {len(errors)} error(s).")
        sys.exit(1)
    print(f"\n[validate] OK ({len(warns)} warning(s)).")


if __name__ == "__main__":
    main()
