# Contributing

This is an early beta. Reports are the most useful thing you can send: use the issue templates, and say what you
did, what you expected and what happened. Take personal details out of logs and screenshots first.

Security problems: follow [SECURITY.md](../SECURITY.md), not a public issue.

Code changes:

1. Open an issue first for anything bigger than a small fix.
2. Add or update a test.
3. Run `python -m pytest` from the repository root, and `npm test` and `npm run build` in `hud/`.
4. Don't commit keys, tokens, personal data or real health exports. Test data must be made up.
5. A new dependency needs a license compatible with Apache 2.0.

By contributing you agree that your work is released under the [Apache 2.0 license](../LICENSE).
