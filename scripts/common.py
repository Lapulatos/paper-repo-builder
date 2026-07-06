"""Shared helpers for the paper-repo-builder pipeline.

Every script in this skill is *config-driven*: it reads two files from the target
repository's ``plan/`` directory so the same code works for any research topic.

- ``plan/taxonomy.json`` — category tree, on-disk directory map, venue tiers, and
  repo metadata (title, intro, anchor, git remote, contact email).
- ``plan/candidates.json`` — the working list of papers, each a ``Candidate`` dict.

Candidate schema (only ``cat``/``title``/``venue``/``year`` are required):

    {
      "cat":      "05.02",            # taxonomy key; dotted keys allow sub-levels
      "title":    "Paper Title",
      "venue":    "OOPSLA",           # short venue token used for tiering
      "year":     2024,
      "arxiv_id": "2412.16179",       # optional
      "doi":      "10.1145/3563292",  # optional
      "url":      "https://...",      # optional landing/PDF page
      "marker":   "A2",               # optional reading marker (A/B/C + 1..3)
      "note":     "free text"         # optional
    }

Keeping this contract in one place means the scoring, dedup, download, verify, and
README stages never disagree about what a "paper" is.
"""
from __future__ import annotations

import json
import ipaddress
import re
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Repo layout resolution


def resolve_repo(repo: Optional[str] = None) -> Path:
    """Return the repository root. Defaults to the current working directory.

    A valid paper repo has (or will have) a ``plan/`` directory; we do not hard
    fail if it is missing so that ``taxonomy`` bootstrap can create it.
    """
    root = Path(repo).resolve() if repo else Path.cwd().resolve()
    return root


def plan_dir(root: Path) -> Path:
    d = root / "plan"
    d.mkdir(parents=True, exist_ok=True)
    return d


def paper_dir(root: Path) -> Path:
    return root / "paper"


# ---------------------------------------------------------------------------
# JSON I/O


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def dump_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def load_taxonomy(root: Path) -> dict:
    tax = load_json(plan_dir(root) / "taxonomy.json")
    if tax is None:
        raise FileNotFoundError(
            f"Missing {root / 'plan' / 'taxonomy.json'}. Create it first — see "
            "references/taxonomy-schema.md or copy assets/taxonomy.template.json."
        )
    return tax


def load_candidates(root: Path, name: str = "candidates.json") -> list[dict]:
    return load_json(plan_dir(root) / name, default=[]) or []


# ---------------------------------------------------------------------------
# Category directory mapping


def cat_dir(tax: dict, cat_key: str) -> str:
    """Map a taxonomy key to its on-disk directory under ``paper/``.

    Falls back to the key itself so a mislabelled entry still lands somewhere
    inspectable instead of crashing the pipeline.
    """
    cats = tax.get("categories", {})
    entry = cats.get(cat_key)
    if entry and entry.get("dir"):
        return entry["dir"]
    return cat_key


def safe_paper_subdir(root: Path, subdir: str) -> Path:
    """Resolve a taxonomy dir under paper/ and reject path traversal."""
    rel = Path(subdir or "")
    if rel.is_absolute():
        raise ValueError(f"taxonomy dir must be relative, got: {subdir!r}")
    base = paper_dir(root).resolve()
    target = (base / rel).resolve()
    if target != base and not target.is_relative_to(base):
        raise ValueError(f"taxonomy dir escapes paper/: {subdir!r}")
    return target


# ---------------------------------------------------------------------------
# Title normalisation, tokenising, similarity (used by dedup + verify)

_STOPWORDS = {
    "a", "an", "the", "of", "and", "or", "in", "on", "for", "to", "with", "via",
    "from", "by", "is", "are", "be", "do", "does", "we", "our", "this", "that",
    "based", "using", "study", "approach", "framework", "system", "toward",
    "towards", "novel", "efficient",
}


def norm_title(t: str) -> str:
    s = (t or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def tokenize(s: str) -> list[str]:
    return [w for w in norm_title(s).split() if w not in _STOPWORDS and len(w) > 1]


def jaccard(a, b) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def title_similarity(t1: str, t2: str) -> float:
    return jaccard(tokenize(t1), tokenize(t2))


# ---------------------------------------------------------------------------
# Filename building (shared by download + browser_download)


def sanitize(s: str) -> str:
    bad = "/\\:*?\"<>|'"
    out = "".join("-" if c in bad else c for c in (s or ""))
    out = re.sub(r"\s+", " ", out).strip().strip(". ")
    return out or "untitled"


def build_filename(venue: Optional[str], year: Any, title: str) -> str:
    """``Venue'Year - Title.pdf`` with a byte-budget guard for long titles."""
    v = sanitize(venue or "Unknown")
    y = str(year) if year else "Unknown"
    t = sanitize(title)
    name = f"{v}'{y} - {t}.pdf"
    if len(name.encode("utf-8")) > 240:
        head = f"{v}'{y} - "
        room = 240 - len(head.encode("utf-8")) - len(".pdf".encode("utf-8"))
        t = t.encode("utf-8")[:room].decode("utf-8", "ignore").rstrip()
        name = f"{head}{t}.pdf"
    return name


def target_path(root: Path, tax: dict, item: dict) -> Path:
    return safe_paper_subdir(root, cat_dir(tax, item["cat"])) / build_filename(
        item.get("venue"), item.get("year"), item["title"]
    )


# ---------------------------------------------------------------------------
# Links


def link_for(item: dict) -> str:
    """Best public link for a candidate, preferring OA arXiv then DOI then URL."""
    if item.get("arxiv_id"):
        return f"https://arxiv.org/abs/{item['arxiv_id']}"
    if item.get("doi"):
        return f"https://doi.org/{item['doi']}"
    return item.get("url") or ""


def is_pdf(data: bytes) -> bool:
    return data[:5] == b"%PDF-"


def is_safe_http_url(url: str) -> bool:
    """Allow only public http(s) URLs for automated candidate downloads."""
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.strip().lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def venue_tier(tax: dict, venue: str) -> str:
    """Bucket a venue into a tier using ``taxonomy.venue_tiers``.

    arXiv (and anything under ``preprint_venues``) => ``Preprint``; unmapped
    venues => ``Other`` so the README matrix always balances.
    """
    v = (venue or "").strip()
    tiers = tax.get("venue_tiers", {})
    for tier, names in tiers.items():
        if v in names:
            return tier
    if v.lower() in {n.lower() for n in tax.get("preprint_venues", ["arXiv"])}:
        return "Preprint"
    return "Other"
