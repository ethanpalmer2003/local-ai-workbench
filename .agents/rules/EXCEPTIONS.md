# Audit exceptions

- Audit exceptions are cases a check deliberately tolerates instead of failing. Their single inventory is [scripts/review/registries/exceptions.py](../../scripts/review/registries/exceptions.py). Run `python -m scripts.review.registries.exceptions` to print every family, owner, count and reason.
- Existing families are frozen in [approved-exceptions.json](../../scripts/review/registries/approved-exceptions.json). The `audit exceptions` gate section fails when a family is added, removed or changes owner or count.
- Adding or expanding an exception needs the user's explicit approval first. Do not edit an allowlist, baseline or the approved snapshot without asking. After approval, run `python -m scripts.review.registries.exceptions --approve`. it asks for confirmation and rewrites the snapshot.
- Removing or narrowing an exception is preferred, but still refresh the snapshot after verifying the removal. A family must name its owner and a concrete reason. directory scan exclusions that define a check's default scope are not audit exceptions.
- Temporary exceptions are not permanent: remove them when the reason ends and refresh the snapshot through the approval path.
