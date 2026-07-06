"""Stage: multi-round metadata & PDF verification.

Two sub-checks catch the two ways a candidate list goes wrong:

  metadata  — Anti-hallucination. Every arXiv id is resolved against the arXiv API
              and its returned title is fuzzily matched against the recorded title;
              every DOI is HEAD/GET-checked against doi.org. Mismatches and dead ids
              are the classic signature of a fabricated citation from an LLM search.

  pdf       — Post-download integrity. For each PDF already on disk, extract the
              first two pages with pdftotext and confirm the recorded title (token
              overlap) and year actually appear — i.e. the file is the paper we
              think it is, not a wrong/served-error PDF.

Run ``metadata`` before downloading (cheap, kills fake entries early) and ``pdf``
after downloading (confirms what landed on disk). Both are parallel.

Reads:  plan/taxonomy.json, plan/candidates.json (or --candidates)
Writes: plan/verify_metadata_report.json  or  plan/verify_pdf_report.json

Usage:
    python scripts/verify.py metadata --repo /path [--workers 8]
    python scripts/verify.py pdf      --repo /path [--workers 8]
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, as_completed
from pathlib import Path
from xml.etree import ElementTree as ET

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    dump_json, load_candidates, load_taxonomy, norm_title, paper_dir,
    plan_dir, resolve_repo, tokenize, jaccard,
)

HEADERS = {"User-Agent": "Mozilla/5.0"}
NS = {"a": "http://www.w3.org/2005/Atom"}


# ─── metadata check (anti-hallucination) ───────────────────────────────────

def fetch_arxiv_title(arxiv_id: str) -> dict:
    url = f"http://export.arxiv.org/api/query?id_list={arxiv_id}"
    try:
        r = requests.get(url, timeout=15, headers=HEADERS)
        if r.status_code != 200:
            return {"status": "http_error", "code": r.status_code}
        root = ET.fromstring(r.text)
    except Exception as e:
        return {"status": "exc", "msg": str(e)}
    entries = root.findall("a:entry", NS)
    if not entries:
        return {"status": "not_found"}
    title_el = entries[0].find("a:title", NS)
    return {"status": "ok", "title": (title_el.text or "").strip() if title_el is not None else ""}


def check_doi(doi: str) -> str:
    try:
        r = requests.get(f"https://doi.org/{doi}", timeout=15, headers=HEADERS,
                         allow_redirects=True)
        return "ok" if r.status_code < 400 else f"http_{r.status_code}"
    except Exception as e:
        return f"exc:{e}"


def check_metadata(item: dict) -> dict:
    out = {"title": item["title"], "cat": item.get("cat"),
           "arxiv_id": item.get("arxiv_id"), "doi": item.get("doi"),
           "issues": []}
    if item.get("arxiv_id"):
        res = fetch_arxiv_title(item["arxiv_id"])
        out["arxiv_status"] = res["status"]
        if res["status"] == "ok":
            n_have, n_got = norm_title(item["title"]), norm_title(res["title"])
            match = (n_have[:40] in n_got) or (n_got[:40] in n_have) \
                or jaccard(tokenize(item["title"]), tokenize(res["title"])) >= 0.6
            if not match:
                out["issues"].append("arxiv_title_mismatch")
                out["arxiv_got"] = res["title"][:100]
        elif res["status"] == "not_found":
            out["issues"].append("arxiv_not_found")
    if item.get("doi"):
        st = check_doi(item["doi"])
        out["doi_status"] = st
        if not st.startswith("ok"):
            out["issues"].append("doi_unreachable")
    if not item.get("arxiv_id") and not item.get("doi") and not item.get("url"):
        out["issues"].append("no_locator")
    out["status"] = "OK" if not out["issues"] else "SUSPECT"
    return out


def run_metadata(root: Path, cand_name: str, workers: int) -> None:
    cands = load_candidates(root, cand_name)
    print(f"[verify:metadata] checking {len(cands)} entries, {workers} workers...")
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(check_metadata, c): c for c in cands}
        for n, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            results.append(r)
            if r["status"] != "OK":
                print(f"  SUSPECT {r['issues']}  {r['title'][:60]}")
    dump_json(plan_dir(root) / "verify_metadata_report.json", results)
    ok = sum(1 for r in results if r["status"] == "OK")
    print(f"\n[verify:metadata] OK={ok} SUSPECT={len(results)-ok} "
          f"-> plan/verify_metadata_report.json")


# ─── pdf check (post-download integrity) ───────────────────────────────────

def first_pages(path: str, n: int = 2) -> str:
    try:
        r = subprocess.run(["pdftotext", "-l", str(n), "-layout", path, "-"],
                           capture_output=True, text=True, timeout=30, errors="replace")
        return r.stdout[:5000]
    except FileNotFoundError:
        return "__ERR__: pdftotext not installed (brew install poppler)"
    except Exception as e:
        return f"__ERR__: {e}"


def _fname_meta(stem: str) -> tuple[str, int]:
    m = re.match(r"^(.+?)'?(\d{4})\s*-\s*(.+)$", stem)
    return (m.group(3).strip(), int(m.group(2))) if m else ("", 0)


def match_candidate(pdf: Path, cands: list[dict]) -> dict | None:
    title, year = _fname_meta(pdf.stem)
    ftoks = tokenize(title or pdf.stem)
    best, best_s = None, 0.0
    for c in cands:
        s = jaccard(ftoks, tokenize(c["title"]))
        if c.get("year") == year:
            s += 0.05
        if s > best_s:
            best, best_s = c, s
    return best if best_s >= 0.3 else None


def check_one_pdf(args) -> dict:
    pdf_str, cand = args
    pdf = Path(pdf_str)
    txt = first_pages(pdf_str)
    base = {"pdf": pdf.name, "cat": cand["cat"], "title": cand["title"]}
    if txt.startswith("__ERR__"):
        return {**base, "status": "extract_err", "msg": txt}
    if "<html" in txt[:500].lower():
        return {**base, "status": "html_not_pdf"}
    # Coverage = fraction of the title's tokens that appear anywhere in the first
    # two pages. This is the right signal for "is this the paper we think it is":
    # the whole title should be present. Symmetric Jaccard would be diluted to
    # near-zero by the hundreds of other tokens on a title page, so it is wrong here.
    head_toks = set(tokenize(txt[:2500]))
    ttoks = tokenize(cand["title"])
    coverage = (sum(1 for t in ttoks if t in head_toks) / len(ttoks)) if ttoks else 0.0
    year_ok = str(cand.get("year", "")) in txt
    issues = []
    if coverage < 0.6:
        issues.append("title")
    if not year_ok and cand.get("year") and cand["year"] >= 1990:
        issues.append("year")
    return {**base, "status": "OK" if not issues else "MISMATCH",
            "issues": issues, "title_coverage": round(coverage, 3),
            "year_in_text": year_ok}


def run_pdf(root: Path, cand_name: str, workers: int) -> None:
    cands = load_candidates(root, cand_name)
    pdfs = sorted(paper_dir(root).rglob("*.pdf"))
    print(f"[verify:pdf] {len(pdfs)} PDFs vs {len(cands)} candidates...")
    tasks, orphans = [], []
    for pdf in pdfs:
        m = match_candidate(pdf, cands)
        (tasks.append((str(pdf), m)) if m else orphans.append(pdf.name))
    results = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(check_one_pdf, t): t for t in tasks}
        for n, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            results.append(r)
            if r["status"] != "OK":
                print(f"  {r['status']:12s} {r.get('issues', [])}  {r['title'][:55]}")
    dump_json(plan_dir(root) / "verify_pdf_report.json",
              {"n_pdfs": len(pdfs), "orphans": orphans, "results": results})
    ok = sum(1 for r in results if r["status"] == "OK")
    print(f"\n[verify:pdf] OK={ok} PROBLEM={len(results)-ok} ORPHAN={len(orphans)} "
          f"-> plan/verify_pdf_report.json")
    for o in orphans:
        print(f"    orphan: {o}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["metadata", "pdf"])
    ap.add_argument("--repo", default=None)
    ap.add_argument("--candidates", default="candidates.json")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    root = resolve_repo(args.repo)
    load_taxonomy(root)  # validate config exists early
    if args.mode == "metadata":
        run_metadata(root, args.candidates, args.workers)
    else:
        run_pdf(root, args.candidates, args.workers)


if __name__ == "__main__":
    main()
