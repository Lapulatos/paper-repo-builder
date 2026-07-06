"""Stage: browser-login download of paywalled PDFs (the core capability).

Uses Playwright driving the *real* Google Chrome binary with a persistent profile
so the user logs in once (institution SSO / Shibboleth) at each publisher, and the
session cookies are reused for every subsequent download. Real Chrome + a few
stealth tweaks drastically cut Cloudflare bot challenges versus bundled Chromium.

Two modes:
    --login     Open the publisher login pages one by one; user signs in; cookies
                persist in plan/.browser-profile/. Run this once (re-run when a
                session expires).
    --manual-login
                Open a normal Chrome window with plan/.browser-profile/ and no
                Playwright automation. Use this when a publisher blocks automated
                login pages with security checks.
    --download  Reuse the saved profile and fetch every still-missing paywalled
                paper listed in plan/download_report.json (status == "failed").

Per-publisher PDF strategies (ACM, IEEE, Springer, ScienceDirect, Wiley, generic
citation_pdf_url meta / first .pdf link) mirror how each site exposes full text.

Concurrency is intentionally 1: a single browser session is single-threaded and
publishers rate-limit aggressively. Politeness sleep between requests.

Reads:  plan/taxonomy.json, plan/download_report.json (or --candidates)
Writes: paper/{cat_dir}/...pdf ; updates plan/download_report.json in place.

Usage:
    python scripts/browser_download.py --repo /path --login
    python scripts/browser_download.py --repo /path --manual-login
    python scripts/browser_download.py --repo /path --download [--limit N] [--cat 05]
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    build_filename, dump_json, is_pdf, is_safe_http_url, load_json,
    load_taxonomy, plan_dir, resolve_repo, target_path,
)

try:
    from playwright.sync_api import sync_playwright, Page
except ImportError:
    print("Playwright not installed. Run:\n"
          "  pip install playwright && playwright install chrome", file=sys.stderr)
    raise

LOGIN_TARGETS = [
    ("ACM Digital Library", "https://dl.acm.org/action/showLogin"),
    ("IEEE Xplore", "https://ieeexplore.ieee.org/Xplorehelp/accessing-content/institutional-sign-in"),
    ("SpringerLink", "https://link.springer.com/signup-login"),
    ("ScienceDirect / Elsevier", "https://www.sciencedirect.com/user/login"),
    ("Wiley Online Library", "https://onlinelibrary.wiley.com/action/showLogin"),
    ("USENIX", "https://www.usenix.org/user/login"),
]


def chrome_binary() -> str:
    """Return a Google Chrome executable for manual login."""
    mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if Path(mac).exists():
        return mac
    for name in ("google-chrome", "google-chrome-stable", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError("Google Chrome executable not found.")


# ─── publisher-specific downloaders ────────────────────────────────────────

def _get(page: Page, url: str) -> bytes | None:
    if not is_safe_http_url(url):
        return None
    try:
        resp = page.request.get(url, timeout=60000)
        if resp.status == 200:
            body = resp.body()
            if is_pdf(body):
                return body
    except Exception:
        pass
    return None


def try_acm(page, url, doi):
    if not doi:
        m = re.search(r"dl\.acm\.org/doi/(?:abs/|pdf/)?(10\.\d{4,9}/[^?&#]+)", url)
        doi = m.group(1) if m else None
    if not doi:
        return None
    return _get(page, f"https://dl.acm.org/doi/pdf/{doi}")


def try_ieee(page, url):
    m = re.search(r"ieeexplore\.ieee\.org/(?:abstract/)?document/(\d+)", url)
    if not m:
        return None
    arn = m.group(1)
    for cand in (f"https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber={arn}",
                 f"https://ieeexplore.ieee.org/stamp/stamp.jsp?tp=&arnumber={arn}"):
        data = _get(page, cand)
        if data:
            return data
    return None


def try_springer(page, url, doi):
    if doi:
        data = _get(page, f"https://link.springer.com/content/pdf/{doi}.pdf")
        if data:
            return data
    try:
        if not is_safe_http_url(url):
            return None
        page.goto(url, timeout=60000, wait_until="domcontentloaded")
        link = page.locator("a[data-track-action='Pdf download']").first
        if link.count():
            href = link.get_attribute("href")
            if href:
                href = href if href.startswith("http") else "https://link.springer.com" + href
                return _get(page, href)
    except Exception:
        pass
    return None


def try_sciencedirect(page, url):
    try:
        if not is_safe_http_url(url):
            return None
        page.goto(url, timeout=60000, wait_until="domcontentloaded")
        for sel in ("a:has-text('Download PDF')", "a.pdf-download-btn-link",
                    "a[aria-label*='PDF']"):
            link = page.locator(sel).first
            if link.count():
                href = link.get_attribute("href")
                if href:
                    full = href if href.startswith("http") else "https://www.sciencedirect.com" + href
                    return _get(page, full)
    except Exception:
        pass
    return None


def try_frontiers(page, url, doi):
    if doi and doi.startswith("10.3389/"):
        data = _get(page, f"https://www.frontiersin.org/articles/{doi}/pdf")
        if data:
            return data
    return try_generic(page, url)


def try_nature(page, url, doi):
    if doi and doi.startswith("10.1038/"):
        suffix = doi.rsplit("/", 1)[-1]
        data = _get(page, f"https://www.nature.com/articles/{suffix}.pdf")
        if data:
            return data
    return try_generic(page, url)


def try_generic(page, url):
    try:
        if not is_safe_http_url(url):
            return None
        page.goto(url, timeout=60000, wait_until="domcontentloaded")
        meta = page.locator("meta[name='citation_pdf_url']").first
        if meta.count():
            href = meta.get_attribute("content")
            if href:
                data = _get(page, href)
                if data:
                    return data
        link = page.locator("a[href$='.pdf']").first
        if link.count():
            href = link.get_attribute("href")
            if href:
                full = href if href.startswith("http") else page.url.rsplit("/", 1)[0] + "/" + href.lstrip("/")
                return _get(page, full)
    except Exception:
        pass
    return None


def dispatch(page, rec):
    if rec.get("arxiv_id"):
        data = _get(page, f"https://arxiv.org/pdf/{rec['arxiv_id']}.pdf")
        if data:
            return data
    url = rec.get("url") or ""
    doi = rec.get("doi")
    landing_url = url or (f"https://doi.org/{doi}" if doi else "")
    if "dl.acm.org" in url or (doi and doi.startswith("10.1145/")):
        data = try_acm(page, url, doi)
        if data:
            return data
    if "ieeexplore.ieee.org" in url:
        data = try_ieee(page, url)
        if data:
            return data
    if "link.springer.com" in url or (doi and any(doi.startswith(p) for p in ("10.1007/", "10.1057/"))):
        data = try_springer(page, landing_url, doi)
        if data:
            return data
    if "frontiersin.org" in url or (doi and doi.startswith("10.3389/")):
        data = try_frontiers(page, landing_url, doi)
        if data:
            return data
    if "nature.com" in url or (doi and doi.startswith("10.1038/")):
        data = try_nature(page, landing_url, doi)
        if data:
            return data
    if "sciencedirect.com" in url or (doi and doi.startswith("10.1016/")):
        data = try_sciencedirect(page, landing_url)
        if data:
            return data
    return try_generic(page, landing_url)


# ─── browser lifecycle ─────────────────────────────────────────────────────

def _launch_dir(pw, user_data_dir: str, headless: bool = False):
    """Launch a persistent context on an arbitrary Chrome user-data-dir.

    Point this at your *real* Chrome profile to inherit its existing publisher
    logins/cookies. Chrome must be fully quit first, or it will refuse the lock.
    """
    Path(user_data_dir).mkdir(parents=True, exist_ok=True)
    return pw.chromium.launch_persistent_context(
        user_data_dir=user_data_dir,
        channel="chrome",
        headless=headless,
        args=["--start-maximized", "--no-first-run", "--no-default-browser-check",
              "--disable-blink-features=AutomationControlled", "--disable-infobars"],
        ignore_default_args=["--enable-automation"],
        viewport=None,
        user_agent=("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"),
    )


def _stealth(ctx):
    ctx.add_init_script(
        "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        "Object.defineProperty(navigator,'plugins',{get:()=>[1,2,3,4,5]});"
        "Object.defineProperty(navigator,'languages',{get:()=>['en-US','en']});"
        "window.chrome={runtime:{}};"
    )


class Browser:
    """Uniform handle over the ways to obtain an already-logged-in context.

    - CDP attach: drive a Chrome the user already has open; we must NOT close it.
    - persistent profile (real or skill-local): we own it and close it.
    """

    def __init__(self, ctx, page, owns_ctx: bool):
        self.ctx = ctx
        self.page = page
        self._owns = owns_ctx

    def new_page(self):
        return self.ctx.new_page()

    def close(self):
        if self._owns:
            try:
                self.ctx.close()
            except Exception:
                pass


def open_browser(pw, *, cdp: str | None, skill_profile: Path,
                 headless: bool = False) -> Browser:
    """Resolve the browser source by precedence: cdp > skill_profile.

    IMPORTANT: this never launches Playwright against your everyday Chrome profile.
    Doing so makes Chrome rewrite that profile's Preferences (disabling extensions,
    dropping the last session) — a previous version offered a --use-chrome option
    for that and it damaged a user's profile. It has been removed. Your two safe
    options are:
      - CDP attach: you start Chrome yourself; we connect without closing it.
      - skill-local profile: a dedicated dir under the repo's plan/, isolated from
        your real Chrome.
    """
    if cdp:
        print(f"[browser] attaching to running Chrome at {cdp} (will not close it) ...")
        try:
            browser = pw.chromium.connect_over_cdp(cdp)
        except Exception as e:
            print(
                "[browser] failed to connect to Chrome DevTools. If Chrome printed "
                "'Opening in existing browser session.', remote debugging did not start. "
                "Fully quit Chrome first, then launch it again with "
                "--remote-debugging-port=9222.",
                file=sys.stderr,
            )
            raise SystemExit(2) from e
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        return Browser(ctx, page, owns_ctx=False)
    print(f"[browser] using isolated skill-local profile: {skill_profile}")
    try:
        ctx = _launch_dir(pw, str(skill_profile), headless)
    except Exception as e:
        print(
            "[browser] failed to open the isolated Chrome profile. It is probably "
            "still open from --manual-login. Close that Chrome window first, then "
            "run --download again.",
            file=sys.stderr,
        )
        raise SystemExit(2) from e
    _stealth(ctx)
    page = ctx.new_page()
    return Browser(ctx, page, owns_ctx=True)


def open_login_session(pw_args: dict) -> None:
    """Open publisher login pages so cookies land in the skill-local profile.

    Not needed when attaching to your own Chrome via --cdp and already signed in.
    """
    print("Opening browser (first launch takes 2-3s)...")
    with sync_playwright() as pw:
        b = open_browser(pw, **pw_args)
        print("\n" + "=" * 70)
        print("Browser up. For each publisher: Sign in -> Institution/Shibboleth -> account.")
        print("Skip any publisher you're already logged into or don't need.")
        print("=" * 70)
        for i, (name, url) in enumerate(LOGIN_TARGETS, 1):
            print(f"\n--- [{i}/{len(LOGIN_TARGETS)}] {name} ---\n    {url}")
            page = b.new_page()
            try:
                page.goto(url, timeout=60000, wait_until="domcontentloaded")
            except Exception as e:
                print(f"    (slow load: {e})")
            input("    Press Enter when logged in / skipped ---> ")
        print("\nAll done. Press Enter to close the browser ---> ", end="")
        input()
        b.close()
    print("[login] done")


def open_manual_login_session(skill_profile: Path) -> None:
    """Open normal Chrome without Playwright so users can pass publisher checks."""
    skill_profile.mkdir(parents=True, exist_ok=True)
    urls = [url for _, url in LOGIN_TARGETS]
    cmd = [
        chrome_binary(),
        f"--user-data-dir={skill_profile}",
        "--no-first-run",
        "--no-default-browser-check",
        *urls,
    ]
    print(f"[manual-login] opening normal Chrome profile: {skill_profile}")
    print("[manual-login] Sign in to the publishers you need.")
    print("[manual-login] Close this Chrome window before pressing Enter here.")
    subprocess.Popen(cmd)
    input("[manual-login] Press Enter after login is complete and Chrome is closed ---> ")
    print("[manual-login] done; run --download next")


def download_all(root: Path, tax: dict, browser_args: dict,
                 report_name: str, limit: int | None, only_cat: str | None) -> None:
    report_path = plan_dir(root) / report_name
    report = load_json(report_path, default=None)
    if report is None:
        print(f"No {report_name}; run scripts/download.py first.", file=sys.stderr)
        return
    # download_report.json is a list of {item, status, ...}; take the failed ones.
    manuals = [r["item"] for r in report if r.get("status") == "failed"]
    if only_cat:
        manuals = [m for m in manuals if str(m.get("cat", "")).startswith(only_cat)]
    if limit:
        manuals = manuals[:limit]
    print(f"[browser] {len(manuals)} paywalled entries to fetch.")

    status_by_title = {r["item"]["title"]: r for r in report}
    n_ok = n_fail = 0
    with sync_playwright() as pw:
        b = open_browser(pw, **browser_args)
        page = b.page
        for i, rec in enumerate(manuals, 1):
            fname = build_filename(rec.get("venue"), rec.get("year"), rec["title"])
            target = target_path(root, tax, rec)
            if target.exists() and target.stat().st_size > 1024:
                rr = status_by_title.get(rec["title"])
                if rr:
                    rr["status"] = "exists"
                    rr["path"] = str(target.relative_to(root))
                continue
            print(f"[{i}/{len(manuals)}] {fname[:88]}")
            try:
                data = dispatch(page, rec)
            except Exception as e:
                print(f"   exception: {e}")
                data = None
            if data:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                rr = status_by_title.get(rec["title"])
                if rr:
                    rr["status"] = "downloaded"
                    rr["src"] = "browser"
                    rr["path"] = str(target.relative_to(root))
                n_ok += 1
                print(f"   ok {len(data)/1024:.0f} KB")
            else:
                n_fail += 1
                print("   fail (still paywalled)")
            if i % 10 == 0:
                dump_json(report_path, report)
                print(f"   -- checkpoint: {n_ok} ok / {n_fail} fail --")
            time.sleep(1.5)
        b.close()
    dump_json(report_path, report)
    print(f"\n[browser] downloaded={n_ok} failed={n_fail}")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Download paywalled PDFs by reusing a logged-in browser.")
    ap.add_argument("--repo", default=None)
    ap.add_argument("--login", action="store_true",
                    help="Open publisher login pages (only needed for the skill-local profile).")
    ap.add_argument("--manual-login", action="store_true",
                    help="Open normal Chrome with the skill-local profile, without Playwright.")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--report", default="download_report.json")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--cat", default=None, help="Only a category prefix, e.g. 05.")

    src = ap.add_argument_group("browser source (default = isolated skill-local profile)")
    src.add_argument("--cdp", default=None,
                     help="Attach to a Chrome YOU started with "
                          "--remote-debugging-port=9222, e.g. http://127.0.0.1:9222 . "
                          "We use that browser session but do not close it or launch "
                          "a separate profile.")
    args = ap.parse_args()

    root = resolve_repo(args.repo)
    skill_profile = plan_dir(root) / ".browser-profile"

    # Only two safe sources: attach to a Chrome the user launched (cdp), or an
    # isolated skill-local profile. We deliberately do NOT launch Playwright
    # against the user's everyday Chrome profile — that makes Chrome rewrite its
    # Preferences and wipes extensions/session.
    browser_args = dict(cdp=args.cdp, skill_profile=skill_profile)

    if args.login:
        open_login_session(browser_args)
    if args.manual_login:
        open_manual_login_session(skill_profile)
    if args.download:
        tax = load_taxonomy(root)
        download_all(root, tax, browser_args, args.report, args.limit, args.cat)
    if not (args.login or args.manual_login or args.download):
        ap.print_help()


if __name__ == "__main__":
    main()
