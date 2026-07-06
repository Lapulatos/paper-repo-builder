# Publisher browser-login download

The `browser_download.py` stage fetches paywalled PDFs (ACM, IEEE, Springer,
Elsevier/ScienceDirect, Wiley, USENIX, …) by reusing the **user's own browser
login** — their institutional subscription. It never bypasses paywalls; it uses the
access the user already has.

## ⚠️ Never automate your everyday Chrome profile

When Playwright launches Chrome on your normal `Default` profile, Chrome starts in
automation mode and **rewrites that profile's `Preferences`/`Secure Preferences`** —
which **disables all your extensions and discards your open tabs / last session**.
An earlier version of this tool exposed a `--use-chrome` flag that launched your real
profile; it damaged a user's setup and has been **removed**. The two sources below are
isolated from your daily Chrome by design.

## Choosing a browser source

The point is to reuse the access **you already have** — safely. Two sources:

### 1. Skill-local profile (recommended, fully isolated)

A dedicated profile under `plan/.browser-profile/`, separate from your real Chrome.
It starts empty, so sign in once; cookies then persist there for reuse.

```
python scripts/browser_download.py --repo <REPO> --login     # sign in per publisher
python scripts/browser_download.py --repo <REPO> --download  # reuse those cookies
```

### 2. Attach to a Chrome you started (`--cdp`)

Launch Chrome yourself with a debug port **and a dedicated `--user-data-dir`** (so it
is not your normal profile), then have the script connect. It uses that browser
session for navigation and PDF requests, but it does not rewrite Chrome preferences
or close the window.

```
# note the separate --user-data-dir; do NOT use your normal profile
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
    --remote-debugging-port=9222 --user-data-dir="$HOME/chrome-papers-profile"
python scripts/browser_download.py --repo <REPO> --cdp http://127.0.0.1:9222 --download
```

Sign in to the publishers once in that window; logins persist in that dir.
Chrome 136+ blocks remote debugging on the default profile anyway, so the dedicated
`--user-data-dir` is required, not just recommended.

## Requirements

- **Real Google Chrome** installed (the script uses `channel="chrome"`, not bundled
  Chromium — the real browser's fingerprint avoids most Cloudflare challenges).
- Playwright: `pip install playwright` (the `chrome` channel needs the app, not
  `playwright install chromium`).
- A **visible display and a human** to complete SSO the first time.
- Run it on the user's machine, in the foreground.

## The `--login` step (skill-local profile)

```
python scripts/browser_download.py --repo <REPO> --login
```


A Chrome window opens each publisher's login page in turn. Sign in (Sign in →
Institution / Shibboleth → your university account) and press Enter in the terminal
to advance. Cookies persist in `plan/.browser-profile/`. Skip publishers you don't
need. **You don't need this when using `--cdp` and are already signed in** — the
session is already there.

If a publisher repeatedly shows security verification in the automated login
window, use the manual login mode instead:

```
python scripts/browser_download.py --repo <REPO> --manual-login
```

This opens normal Chrome with the same isolated profile at `plan/.browser-profile/`,
without Playwright controlling the login pages. Sign in there, return to the
terminal, and then run `--download`.

## The download step

```
python scripts/browser_download.py --repo <REPO> --download [--cdp URL] \
    [--limit N] [--cat 05]
```

Iterates the `status:"failed"` (paywalled) entries from `plan/download_report.json`,
applies the right per-publisher PDF strategy through the logged-in session, saves
into `paper/<dir>/...pdf`, updates the report in place, and checkpoints every 10.
Candidate URLs must be public `http`/`https` URLs; localhost, private IP ranges, and
non-web schemes are skipped.

## Per-publisher strategy (what the script tries)

| Publisher | Method |
|---|---|
| ACM (`dl.acm.org`, DOI `10.1145/…`) | GET `dl.acm.org/doi/pdf/<DOI>` with session cookies. |
| IEEE (`ieeexplore.ieee.org`) | `stampPDF/getPDF.jsp` then `stamp/stamp.jsp?arnumber=<id>`. |
| Springer (`link.springer.com`, DOI `10.1007/…`) | `content/pdf/<DOI>.pdf`, else the `Pdf download` link on the landing page. |
| ScienceDirect (`sciencedirect.com`, DOI `10.1016/…`) | click the Download-PDF link on the article page. |
| Generic | `citation_pdf_url` meta tag, else the first `.pdf` link on the page. |

Every fetch validates the `%PDF-` magic bytes, so an HTML paywall/error page is
never saved as a PDF.

## Politeness & robustness

- The stage is **serial by design** — one login session, and publishers rate-limit
  hard. A 1.5s sleep sits between requests.
- Session expired mid-run? Re-run `--login` for the affected publisher, then
  `--download` again; already-downloaded files are skipped.
- Persistent failures usually mean: no subscription for that venue, a moved PDF
  endpoint, or a hard bot check. Leave them in the backlog and grab them manually;
  `plan/manual_download.md` lists every link.

## Ethics

Only download what the user's subscription entitles them to, at a polite rate, for
personal research use. This is the same access a human gets clicking "Download PDF"
while logged in — just batched.
