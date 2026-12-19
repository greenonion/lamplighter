# Lamplighter Daily Publishing Implementation Plan

**Goal:** Keep the existing Lamplighter RSS subscription fresh every day at 06:15 Europe/Athens, with a manual refresh button.

**Architecture:** Reuse the local preview’s selector to merge new entries into the checked-in RSS. Actions commits only a changed feed and directly deploys a three-file Pages artifact; the same workflow can also deploy human edits to the static site. The checked-in RSS is the durable deduplication history.

**Tech Stack:** Python 3.11 standard library, GitHub Actions, GitHub Pages.

## Global Constraints

- One `15 6 * * *` schedule with `timezone: Europe/Athens`; use `workflow_dispatch` for extra refreshes.
- Keep the existing HTTPS subscription URL, icon, all articles and GUIDs. No caps, trimming, custom credentials, or DNS changes.
- Preserve the tested selector rules. Zero new entries must leave the feed byte-for-byte unchanged and result in no Git commit.
- Compare published bytes on manual/scheduled runs: deploy if the RSS differs or cannot be fetched, so a failed deployment can recover even if the feed commit already exists.
- Use the repository's built-in `GITHUB_TOKEN` with job-scoped permissions. Do not rely on its commits triggering branch-based Pages builds.

---

### Task 1: Atomically merge a batch

**Files:** Edit `preview.py` and `test_preview.py`; add `refresh.py` and `test_refresh.py`.

**Interfaces:** `collect_articles(sources) -> tuple[list[Article], dict[str, str]]` returns dated candidates and per-feed errors. `merge_feed(data, articles, now) -> tuple[bytes, int]` returns original or updated XML and insertion count. `refresh_file(path, articles, now) -> int` replaces the file only when new articles exist.

- [ ] Add tests for two fresh items in date order, a tracking-only duplicate, unchanged old GUIDs and artwork, a no-op second run, and malformed input that stays untouched. Assert publisher prefixes, original dates and authors on new items.
- [ ] Run `PYTHONDONTWRITEBYTECODE=1 python3.11 -m unittest -v test_refresh test_preview`; expect failures before the publisher exists.
- [ ] Extract the shared fetch step from `preview.py`, retain optional `dc:creator` metadata, and implement the merge with `ElementTree`. Deduplicate existing GUIDs and article links, keep existing item order, and put new entries first. When changed, set channel `lastBuildDate` and update its latest item date, validate, and atomically replace the old file.

```python
updated, added = merge_feed(path.read_bytes(), selected, now)
if not added:
    return 0
```

- [ ] Re-run tests. Invoke `refresh.py --feed /tmp/lamplighter-rss-test.xml` on a copy, then again to check that no items repeat or existing records change.

### Task 2: Schedule and deploy the existing site

**Files:** Add `.github/workflows/lamplighter.yml`; update `README.md`.

- [ ] Trigger the workflow on the daily Athens schedule, manual dispatch, and pushes to `main`. Only schedule and dispatch fetch upstream articles; pushes deploy human edits. Use per-workflow non-cancelling concurrency and checkout current `main` to read the latest durable state.

```yaml
on:
  schedule:
    - cron: '15 6 * * *'
      timezone: Europe/Athens
  workflow_dispatch:
  push:
    branches: [main]
```

- [ ] Run the focused tests on Actions before fetching. On refresh, verify and commit only `lamplighter.xml` if changed. Package `index.html`, `lantern.png`, and `lamplighter.xml`; use `upload-pages-artifact` and a separate `deploy-pages` job with Pages and OIDC permissions. Document the workflow and manual refresh instructions.
- [ ] Validate YAML and test the publisher, commit and push. Switch this repository’s Pages source to `build_type=workflow` using `gh api --method PUT repos/greenonion/lamplighter/pages -f build_type=workflow`. Trigger a real manual run to verify schedule configuration, Git write permissions if there are new entries, and artifact deployment.
- [ ] Fetch the original subscription URL after deployment and compare it with `origin/main:lamplighter.xml`. Recheck the homepage and icon. Confirm the original IDs are still present and note that GitHub may delay a scheduled start.