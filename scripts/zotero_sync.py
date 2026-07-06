"""Stage (optional): sync candidates into a Zotero collection tree.

Only runs when the user explicitly asks and provides credentials. It mirrors the
taxonomy as Zotero collections (one parent + one sub-collection per top-level
category) and creates one Zotero item per candidate, filed into its category's
collection. Items are typed "preprint" for arXiv entries and "conferencePaper"
otherwise, and submitted in batches of 50 (the Zotero API limit).

Credentials come from the environment (never hard-code):
    ZOTERO_API_KEY, ZOTERO_LIBRARY_ID  [, ZOTERO_LIBRARY_TYPE=users|groups]

Reads:  plan/taxonomy.json, plan/candidates.json (or --candidates)
Writes: plan/zotero_collections.json, plan/zotero_items_created.json

Usage:
    export ZOTERO_API_KEY=... ZOTERO_LIBRARY_ID=...
    python scripts/zotero_sync.py collections --repo /path
    python scripts/zotero_sync.py items       --repo /path
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    dump_json, link_for, load_candidates, load_json, load_taxonomy,
    plan_dir, resolve_repo,
)

API_KEY = os.environ.get("ZOTERO_API_KEY", "")
LIB_ID = os.environ.get("ZOTERO_LIBRARY_ID", "")
LIB_TYPE = os.environ.get("ZOTERO_LIBRARY_TYPE", "users")
BASE = f"https://api.zotero.org/{LIB_TYPE}/{LIB_ID}"
HDR = {"Zotero-API-Version": "3", "Zotero-API-Key": API_KEY,
       "Content-Type": "application/json"}


def _require_creds() -> None:
    if not API_KEY or not LIB_ID:
        print("Set ZOTERO_API_KEY and ZOTERO_LIBRARY_ID in the environment first.",
              file=sys.stderr)
        sys.exit(1)


def top_level(cat_key: str) -> str:
    return str(cat_key).split(".")[0]


def create_collections(root: Path, tax: dict) -> None:
    _require_creds()
    parent_name = tax.get("zotero_collection") or tax.get("title", "Papers")
    cats = tax.get("categories", {})
    tops = [k for k in cats if "." not in k]

    # 1. parent collection
    resp = requests.post(f"{BASE}/collections", headers=HDR,
                         json=[{"name": parent_name}], timeout=60)
    resp.raise_for_status()
    parent_key = resp.json()["successful"]["0"]["key"]
    col_map = {"_parent": parent_key}

    # 2. one sub-collection per top-level category, batched
    payload = [{"name": f"{k}. {cats[k].get('title', k)}"[:255],
                "parentCollection": parent_key} for k in tops]
    for i in range(0, len(payload), 50):
        r = requests.post(f"{BASE}/collections", headers=HDR,
                          json=payload[i:i + 50], timeout=60)
        r.raise_for_status()
        for idx, data in r.json().get("successful", {}).items():
            col_map[tops[i + int(idx)]] = data["key"]
        time.sleep(0.4)

    dump_json(plan_dir(root) / "zotero_collections.json", col_map)
    print(f"[zotero] created parent + {len(tops)} sub-collections "
          f"-> plan/zotero_collections.json")


def parse_authors(s: str) -> list[dict]:
    if not s:
        return []
    s = re.sub(r"\s+et al\.?", "", s)
    parts = [p.strip() for p in re.split(r",\s*|\s+and\s+", s) if p.strip()]
    creators = []
    for p in parts[:8]:
        toks = p.split()
        if len(toks) >= 2:
            creators.append({"creatorType": "author",
                             "firstName": toks[0], "lastName": " ".join(toks[1:])})
        else:
            creators.append({"creatorType": "author", "name": p})
    return creators


def build_item(c: dict, tax: dict, col_map: dict) -> dict:
    is_arxiv = bool(c.get("arxiv_id")) or (c.get("venue", "").lower() == "arxiv")
    itype = "preprint" if is_arxiv else "conferencePaper"
    top = top_level(c["cat"])
    cols = [k for k in (col_map.get(top), col_map.get("_parent")) if k]
    tag_ns = tax.get("zotero_collection") or tax.get("title", "papers")
    tags = [{"tag": tag_ns}, {"tag": f"cat:{c['cat']}"}]
    if c.get("venue"):
        tags.append({"tag": f"venue:{c['venue']}"})
    item = {
        "itemType": itype,
        "title": c.get("title", ""),
        "creators": parse_authors(c.get("authors", "")),
        "abstractNote": c.get("note", ""),
        "url": link_for(c),
        "date": str(c.get("year", "")),
        "tags": tags,
        "collections": cols,
    }
    if itype == "preprint":
        item["repository"] = "arXiv"
        item["archiveID"] = c.get("arxiv_id", "")
    else:
        item["proceedingsTitle"] = c.get("venue", "")
    return item


def create_items(root: Path, tax: dict, cand_name: str) -> None:
    _require_creds()
    col_map = load_json(plan_dir(root) / "zotero_collections.json")
    if not col_map:
        print("Run `zotero_sync.py collections` first.", file=sys.stderr)
        sys.exit(1)
    cands = load_candidates(root, cand_name)
    created, skipped = [], []
    for i in range(0, len(cands), 50):
        batch = cands[i:i + 50]
        payload, meta = [], []
        for c in batch:
            it = build_item(c, tax, col_map)
            if not it["collections"]:
                skipped.append({"title": c["title"], "reason": "no collection"})
                continue
            payload.append(it)
            meta.append(c)
        if not payload:
            continue
        r = requests.post(f"{BASE}/items", headers=HDR, json=payload, timeout=60)
        r.raise_for_status()
        for idx, data in r.json().get("successful", {}).items():
            created.append({"key": data["key"], "title": meta[int(idx)]["title"]})
        print(f"[zotero] batch {i}-{i+len(batch)}: +{len(r.json().get('successful', {}))}")
        time.sleep(0.5)
    dump_json(plan_dir(root) / "zotero_items_created.json",
              {"items": created, "skipped": skipped})
    print(f"[zotero] created={len(created)} skipped={len(skipped)} "
          f"-> plan/zotero_items_created.json")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["collections", "items"])
    ap.add_argument("--repo", default=None)
    ap.add_argument("--candidates", default="candidates.json")
    args = ap.parse_args()
    root = resolve_repo(args.repo)
    tax = load_taxonomy(root)
    if args.mode == "collections":
        create_collections(root, tax)
    else:
        create_items(root, tax, args.candidates)


if __name__ == "__main__":
    main()
