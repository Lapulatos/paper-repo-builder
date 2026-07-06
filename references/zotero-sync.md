# Optional Zotero sync

Mirror the repo's taxonomy into a Zotero collection tree and file every candidate
into its category. **Opt-in only** — run it when the user asks and has credentials.

## Credentials (environment only — never hard-code)

```
export ZOTERO_API_KEY=...          # from zotero.org/settings/keys (needs write)
export ZOTERO_LIBRARY_ID=...       # user id (Settings) or group id
export ZOTERO_LIBRARY_TYPE=users   # or "groups"
```

## Two steps

```
python scripts/zotero_sync.py collections --repo <REPO>
python scripts/zotero_sync.py items       --repo <REPO>
```

1. **collections** — creates one parent collection (named `zotero_collection` or the
   repo `title`) and one sub-collection per top-level category. Saves the key map to
   `plan/zotero_collections.json`.
2. **items** — creates one Zotero item per candidate (batches of 50, the API limit):
   `preprint` for arXiv entries, `conferencePaper` otherwise. Each item is filed into
   its top-level category collection and the parent, tagged `cat:<key>` and
   `venue:<venue>`. Saves results to `plan/zotero_items_created.json`.

## Notes

- Idempotency: re-running `items` creates duplicates (the Zotero API has no upsert
  by title). Run it once per candidate set, or clear the collection first.
- `authors` on a candidate improves the created item; without it the item still has
  title/venue/year/url.
- This skill deliberately keeps Zotero optional and lightweight. For a full
  Zotero-centric or Obsidian-linked workflow, hand off to the dedicated
  `zotero-obsidian-bridge` / `obsidian-literature-workflow` skills.
