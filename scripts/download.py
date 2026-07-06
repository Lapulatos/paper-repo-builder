"""Stage: open-access download.

Parallel PDF fetch for candidates whose full text is freely reachable — arXiv,
direct ``.pdf`` URLs, and Unpaywall's best OA location by DOI. Paywalled papers
(ACM/IEEE/Springer/Elsevier landing pages with no OA copy) are left for the
browser-login stage (``browser_download.py``).

Reads:  plan/taxonomy.json, plan/candidates.json
Writes: paper/{cat_dir}/{Venue}'{Year} - {Title}.pdf
        plan/download_report.json   (per-item status)
        plan/manual_download.md     (backlog for the browser stage)

Usage:
    python scripts/download.py --repo /path/to/repo [--workers 6] [--email you@x.edu]
"""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    dump_json, is_pdf, is_safe_http_url, load_candidates, load_taxonomy,
    paper_dir, plan_dir, resolve_repo, target_path,
)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
HEADERS = {"User-Agent": UA}
TIMEOUT = 60
MAX_BYTES = 80 * 1024 * 1024


def download(url: str) -> bytes | None:
    if not is_safe_http_url(url):
        return None
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT,
                         allow_redirects=True, stream=True)
        if r.status_code >= 400:
            return None
        chunks, size = [], 0
        for chunk in r.iter_content(chunk_size=65536):
            if not chunk:
                continue
            chunks.append(chunk)
            size += len(chunk)
            if size > MAX_BYTES:
                return None
        data = b"".join(chunks)
        return data if is_pdf(data) else None
    except Exception:
        return None


def try_unpaywall(doi: str, email: str) -> str | None:
    try:
        r = requests.get(f"https://api.unpaywall.org/v2/{doi}?email={email}",
                         timeout=TIMEOUT, headers=HEADERS)
        if r.status_code != 200:
            return None
        loc = (r.json() or {}).get("best_oa_location") or {}
        return loc.get("url_for_pdf") or loc.get("url")
    except Exception:
        return None


def handle(root: Path, tax: dict, item: dict, email: str) -> dict:
    out = target_path(root, tax, item)
    out.parent.mkdir(parents=True, exist_ok=True)
    rel = str(out.relative_to(root))
    if out.exists() and out.stat().st_size > 1024:
        return {"item": item, "status": "exists", "path": rel}

    tried: list[tuple[str, str]] = []

    def attempt(url: str, src: str) -> dict | None:
        data = download(url)
        tried.append((url, "ok" if data else "fail"))
        if data:
            out.write_bytes(data)
            return {"item": item, "status": "downloaded", "src": src,
                    "path": rel, "tried": tried}
        return None

    # 1. arXiv is the most reliable OA source.
    if item.get("arxiv_id"):
        r = attempt(f"https://arxiv.org/pdf/{item['arxiv_id']}.pdf", "arxiv")
        if r:
            return r
    # 2. Direct .pdf URL.
    if item.get("url") and item["url"].endswith(".pdf"):
        r = attempt(item["url"], "direct")
        if r:
            return r
    # 3. Unpaywall best OA location by DOI.
    if item.get("doi"):
        u = try_unpaywall(item["doi"], email)
        if u:
            r = attempt(u, "unpaywall")
            if r:
                return r

    return {"item": item, "status": "failed", "tried": tried}


def write_manual_backlog(root: Path, results: list[dict]) -> Path:
    lines = ["# Manual / browser-login download backlog\n",
             "These need the browser-login stage (browser_download.py) because no "
             "open-access copy was found.\n"]
    for r in results:
        if r["status"] != "failed":
            continue
        it = r["item"]
        lines.append(f"- ({it.get('venue')} {it.get('year')}) {it['title']}")
        if it.get("arxiv_id"):
            lines.append(f"  - arXiv: https://arxiv.org/abs/{it['arxiv_id']}")
        if it.get("doi"):
            lines.append(f"  - DOI: https://doi.org/{it['doi']}")
        if it.get("url"):
            lines.append(f"  - URL: {it['url']}")
    path = plan_dir(root) / "manual_download.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=None, help="Repo root (default: cwd).")
    ap.add_argument("--candidates", default="candidates.json")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--email", default="research@example.com",
                    help="Contact email for the Unpaywall API.")
    args = ap.parse_args()

    root = resolve_repo(args.repo)
    tax = load_taxonomy(root)
    # taxonomy may carry a default contact email
    email = tax.get("contact_email") or args.email
    cands = load_candidates(root, args.candidates)
    print(f"[download] {len(cands)} candidates, {args.workers} workers, OA only.")
    paper_dir(root).mkdir(parents=True, exist_ok=True)

    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(handle, root, tax, c, email): c for c in cands}
        for n, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            results.append(r)
            print(f"  [{n:3d}/{len(cands)}] {r['status']:11s} {r['item']['title'][:60]}")
            sys.stdout.flush()

    dump_json(plan_dir(root) / "download_report.json", results)
    backlog = write_manual_backlog(root, results)

    ok = sum(1 for r in results if r["status"] in ("downloaded", "exists"))
    fail = sum(1 for r in results if r["status"] == "failed")
    print(f"\n[download] ok={ok} fail={fail}")
    print(f"[download] report -> plan/download_report.json")
    print(f"[download] {fail} paywalled entries -> {backlog.relative_to(root)} "
          f"(run browser_download.py next)")


if __name__ == "__main__":
    main()
