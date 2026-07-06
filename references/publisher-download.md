# Publisher browser-login download

The `browser_download.py` stage fetches paywalled PDFs (ACM, IEEE, Springer,
Elsevier/ScienceDirect, Wiley, USENIX, …) by reusing the **user's own browser
login** — their institutional subscription. It never bypasses paywalls; it uses the
access the user already has.

## Choosing a browser source

The whole point is to reuse the access **you already have**. Three sources, in order
of preference:

### 1. Reuse your real Chrome profile (recommended)

Launches Chrome on your everyday profile, so its existing ACM / IEEE / Springer /
Elsevier logins and cache come with it — usually no `--login` step needed at all.

```
# Fully quit Chrome first (it locks its profile), then:
python scripts/browser_download.py --repo <REPO> --use-chrome --download
```

`--use-chrome` uses the OS-default Chrome user-data-dir
(`~/Library/Application Support/Google/Chrome` on macOS). To point at a specific
profile directory, pass `--chrome-profile "/path/to/User Data"` instead.

### 2. Attach to an already-running Chrome (no need to quit it)

If you don't want to close your browser, start Chrome with a debug port and attach:

```
# start (or restart) Chrome with a DevTools endpoint:
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --remote-debugging-port=9222
python scripts/browser_download.py --repo <REPO> --cdp http://127.0.0.1:9222 --download
```

The script drives your live window and never closes it.

### 3. Skill-local profile (fallback, fresh login)

With no source flag, the script uses a dedicated profile under
`plan/.browser-profile/`. It starts empty, so you must log in once:

```
python scripts/browser_download.py --repo <REPO> --login     # sign in per publisher
python scripts/browser_download.py --repo <REPO> --download  # reuse those cookies
```

Use this only if you'd rather not touch your main Chrome profile.

## Requirements

- **Real Google Chrome** installed (the script uses `channel="chrome"`, not bundled
  Chromium — the real browser's fingerprint avoids most Cloudflare challenges).
- Playwright: `pip install playwright` (the `chrome` channel needs the app, not
  `playwright install chromium`).
- A **visible display and a human** for any SSO the profile doesn't already hold.
  This stage cannot run headless or unattended when a login is actually required.
- Run it on the user's machine, in the foreground.

## The `--login` step (skill-local profile only)

```
python scripts/browser_download.py --repo <REPO> --login
```

A Chrome window opens each publisher's login page in turn. Sign in (Sign in →
Institution / Shibboleth → your university account) and press Enter in the terminal
to advance. Cookies persist in `plan/.browser-profile/`. Skip publishers you don't
need. **You don't need this when using `--use-chrome` or `--cdp` and are already
signed in** — the session is already there.

## The download step

```
python scripts/browser_download.py --repo <REPO> --download [--use-chrome|--cdp URL] \
    [--limit N] [--cat 05]
```

Iterates the `status:"failed"` (paywalled) entries from `plan/download_report.json`,
applies the right per-publisher PDF strategy through the logged-in session, saves
into `paper/<dir>/...pdf`, updates the report in place, and checkpoints every 10.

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
