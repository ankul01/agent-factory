---
status: active
---

# 0001 — Zero-dollar free-tier first

## Decision

- Keep hosting, CI, and model calls on the free tier.

## Constraints

- No paid SaaS, long-running server, or unbounded LLM or API loop.
- Engine tests stay offline with mocked HTTP and subprocess calls.
- Bound every primitives prompt block at 4000 characters.

## Do Not

- Do not log API keys, webhook secrets, or deploy hook URLs, or set a secret on NEXT_PUBLIC_*.