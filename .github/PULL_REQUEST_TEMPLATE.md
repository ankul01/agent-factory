## Summary

<!-- Short paragraph: what changed and why. -->

## Linked plan / issue

<!-- Path to an approved plan under docs/plans/ or a GitHub issue link. -->

## Verification

- [ ] If `engine/` changed: `cd engine && uv run ruff check . && uv run pytest -v`
- [ ] If `src/` changed: `npm run lint && npx tsc --noEmit && npm run build && npm test`

## Security / protected paths

- [ ] This PR does **not** modify `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, or root `.agent-factory.yml` unless the linked plan explicitly allows it.
- [ ] The diff contains no live secrets, API keys, or real `.env` values.