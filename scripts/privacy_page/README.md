# D13-1 Privacy page fix

> Merge note (Claude Duet round 12-14 merge): the D12-18 privacy page and the D10-18 delete script this
> package corrects are not in this repo yet, so nothing is replaced here. Keep it as the corrected source:
> when those land, copy `fix/` over them and run `layout_check.py` on the result. Tests run from the repo suite.

D12-18's privacy page and the D10-18 delete script both used the old data map, which lists user data only
inside `app` (`app/data/chat` and so on). D12-2 settled the layout: user data sits beside `app` in the install
folder, so after a safe update the old map finds nothing to delete. This package holds only the corrected files.

## Drop-in files

| File here | Replaces | What changed |
|---|---|---|
| `fix/privacy-page/data/data-map.json` | D12-18 `data/data-map.json` | Now D12-2's `privacy-data-map2.json`: each category lists the new place and the old one |
| `fix/privacy-page/privacy.py` | D12-18 `privacy.py` | Page says "the folder the app is installed in"; CHECK.md note points at D12-2 instead of the old disagreement |
| `fix/privacy-page/PRIVACY.md`, `CHECK.md` | D12-18 rendered files | Re-rendered from the two files above and D12-18's unchanged `page.json` |
| `fix/delete/data-map.json` | D10-18 `data-map.json` | Same map as the page uses |
| `fix/delete/PRIVACY-DATA-MAP.md` | D10-18 `PRIVACY-DATA-MAP.md` | Path column, status line, settings row and Not verified list follow D12-2 |

`delete_my_data.ps1` and `delete_model.py` need no code change: both read `data-map.json` next to them.
One help line in `delete_my_data.ps1` still says settings means `.env`; with the new map it also covers
`data/settings.json`. That one-line text edit is left for the merge (the script was not copied here).

## The new check

`layout_check.py` (with D12-2's `layout.json`) fails if any path in a data map, CHECK.md or PRIVACY-DATA-MAP.md is
not in D12-2's layout, and also if a current-layout path such as `data/chat` is missing. The second rule is what
catches the old map: its `app/data/...` paths are still allowed (old installs) but it never lists `data/chat`.

    python layout_check.py fix/privacy-page/data/data-map.json fix/delete/data-map.json fix/privacy-page/CHECK.md fix/delete/PRIVACY-DATA-MAP.md
    python -m unittest discover -s tests

`tests/carried/` holds unchanged copies the tests need (D12-18 `page.json`, the old map, D10-18 `delete_model.py`).
They are not part of the fix.

## Verified / Not verified

Verified (Linux, Python 3.11, 3.12, 3.13):
- All four corrected files pass the layout check; the old map and D12-18's old CHECK.md each fail with 11 problems.
- D12-18's page rules still pass (0 problems) with the new map; PRIVACY.md shows no paths.
- The unchanged D10-18 delete code with the new map removes user data in the new layout, the old layout and a
  mixed install, keeps app code, and keeps settings unless asked. With the old map it finds nothing after a safe update.

Not verified:
- Windows: `delete_my_data.ps1` was not run with the new map (no PowerShell here).
- The layout against the live app code (D12-2's own Not verified list still applies).
