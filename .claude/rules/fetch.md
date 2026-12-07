---
paths:
  - "scripts/fetch/**"
  - "scripts/validate/**"
  - "configs/validation.yaml"
---

# Fetchers, validation and the refresh

**Frozen (2026-12-07):** `data/raw/` takes no new rows and the refresh is retired. These fetchers are a record of how the data was collected; their live versions are in the `market-data` repository. Do not run them here. The rules below describe how they worked.

- Write raw data only through `append_rows` in `scripts/fetch/common.py`: a row is appended when its key is new or its values changed, with `retrieved_at`. Never rewrite or sort a raw file.
- Use `http_get` from `common.py` (retries with backoff for HTTP 429, 5xx and network errors). Exit codes: 0 all fetched, 2 some failed (the rest still appended), 3 more than 30% failed.
- Never print, log or store keys, cookies, crumbs or URLs that contain them. Error messages show the series name and the status code only.
- Do not imitate a browser to get past a site's bot detection or consent page. If a source refuses scripted access, report it and stop using it.
- Date each value by when it became known in the source's own time zone; record the as-of time in `configs/panel.yaml` for new daily series.
- A new raw file goes into `write_manifest` (common.py) and `scripts/validate/check_data.py` in the same PR.
- `refresh_daily.sh` must stay safe to run unattended: it stops on a dirty tree, never force-pushes, waits `sleep 30` before `gh pr checks --watch`, and merges only when `check_data` passes. Report-only steps never stop the run.
