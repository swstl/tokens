# tokens

A live counter of every Claude Code token I have used, with what it would have cost at API prices.
Filter by period, model and token type, and compare against the subscription price for the same period.

- `server.py`: stores usage in SQLite (`/data/tokens.db`) and serves the page. Needs `INGEST_KEY_SHA256`,
  the SHA-256 hex of the ingest key (`printf %s "$KEY" | sha256sum`), so the server never holds the key itself.
- `push.py`: reads new lines from `~/.claude/projects/**/*.jsonl` and sends them to `/api/ingest`.
  Needs `TOKENS_URL` (the site) and `TOKENS_KEY` (the ingest key).
- `lang/<code>.json`: all page text, one file per language, picked top right. To add a language,
  copy `lang/en.json`, translate the values and set `name` and `locale`.
- `test.py`: self-check, `python3 test.py`.

`/badge` is an SVG card with the running total for a GitHub README:
`![Claude Code usage](https://<your-site>/badge)`. `/badge.png` is the same card as PNG for Discord,
and the page has OpenGraph tags, so a pasted link to the site shows the card.

Counting starts at `START` in `server.py` (2026-12-01); older usage is dropped. From there rows are
never deleted, so the total keeps counting after Claude Code cleans up old transcripts.
Prices live in `PRICES` in `server.py`.

## Run the pusher every 30 seconds (systemd user timer)

`~/.config/systemd/user/tokens-push.service`

```ini
[Service]
Type=oneshot
EnvironmentFile=%h/.config/tokens-push.env
ExecStart=/usr/bin/python3 /path/to/tokens/push.py
```

`~/.config/systemd/user/tokens-push.timer`

```ini
[Timer]
OnBootSec=30s
OnUnitActiveSec=30s
AccuracySec=5s

[Install]
WantedBy=timers.target
```

`~/.config/tokens-push.env` holds `TOKENS_URL=...` and `TOKENS_KEY=...`. Then `systemctl --user enable --now tokens-push.timer`.
