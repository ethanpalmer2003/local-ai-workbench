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

- Every workbench behavior change adds or updates a `src/review/checks/workbench/frontend_wiring.py`
  audit and its test.
- Browser UI assets live under `ui/speech` and `ui/shared/browser`.

## Labels and tabs

- One canonical name per UI surface: view id, route key, label and URL path match. Labels start
  broad and then specific, as in `Engines: LLM`. The header memory unit control switches every
  formatter between GiB (default) and GB. nonlocal key usage lives on the Non-local tab.
  Settings: Model opens from the first tab row.
- Tab rows hold at most five buttons. Split a row into a new broad group instead of wrapping it.

## Routes

- Route paths are broad first and identify the page, as in `/tts/compare/` and `/practice/language/`.
  Query strings only modify the same page or API resource, such as `?embed=workbench`, `?folder=`,
  `?path=`, `?lines=` or `?wait=`. Never use a query parameter to select another page.
- The front-end wiring audit rejects specific-first labels, legacy link aliases, redirects, old
  route spellings and query-selected pages. Rename the canonical surface instead of adding an
  old-link path.
### Browser pages

- Standalone browser pages: `/practice/language/` and `/test/full-stack/`. Other tools and checks become controls in workbench or those pages, not new entry points. `/tts/compare/` and `/settings/model/` are embedded views.
- Only `/practice/language/` is public. Loopback clients on this PC need no token. remote LAN clients need the token for every other workbench and speech workspace route.
- Shared launchers replace a previous instance by launch identity through
  `src/shared/launch_guard.py`. Do not add per-launcher takeover code.
