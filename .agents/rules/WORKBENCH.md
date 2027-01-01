# Workbench

## Data and rendering

- The backend defines workbench structure and data: views, groups, labels, routes, commands,
  filters, default flags and section metadata come from `/api/ui` or the source config module.
  The frontend modules only render.
- Load data once per page session. Do not poll or use TTL refresh. The header Refresh control
  and writes are the only cache invalidations.
- Static UI text is terse fragments, never explanatory sentences.
- Model labels use basenames, never file paths.
- Repo-wide audits enforce terse prose, explicit refresh, basename model labels and root launch
  ownership across every launcher.

## Tables

- Tables shrink to their content width. Every table declares a real default column sort and shows
  the current sort with a reset control.

## Changes and launches

- Every workbench behavior change adds or updates a `scripts/review/checks/workbench/frontend_wiring.py`
  audit and its test.
- Browser UI assets live under `ui/speech` and `ui/shared/browser`.
- One canonical name per UI surface: view id, route key, label and URL path match. The header memory
  unit control switches every formatter between GiB (default) and GB. nonlocal key usage lives on the
  Non-local tab. Model settings opens from the first tab row.
### Browser pages

- Standalone browser pages: `/language-practice` and `/fullstacktest/`. Other tools and checks become controls in workbench or those pages, not new entry points. `/compare-tts/` and `/modelsettings/` are embedded views.
- Only `/language-practice` is public. Loopback clients on this PC need no token; remote LAN clients need the token for every other workbench and speech workspace route.
- Shared launchers replace a previous instance by launch identity through
  `scripts/shared/launch_guard.py`. Do not add per-launcher takeover code.
