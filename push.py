#!/usr/bin/env python3
"""Send new Claude Code token usage from ~/.claude/projects to the tokens site.

Reads only the bytes added since the last run (offsets in ~/.local/state/tokens-push.json).
Env: TOKENS_URL and TOKENS_KEY (required), CLAUDE_CONFIG_DIR (optional).
"""
import glob
import json
import os
import urllib.request
from datetime import datetime

URL = os.environ['TOKENS_URL'].rstrip('/') + '/api/ingest'
ROOT = os.path.expanduser(os.environ.get('CLAUDE_CONFIG_DIR', '~/.claude')) + '/projects'
STATE = os.path.expanduser('~/.local/state/tokens-push.json')


def parse(line):
    """One transcript line -> [id, ts, local day, model, speed, input, output, write 5m, write 1h, read]."""
    if '"usage"' not in line:
        return None
    try:
        e = json.loads(line)
    except ValueError:
        return None
    m = e.get('message') or {}
    u = m.get('usage')
    if e.get('type') != 'assistant' or not u or not m.get('id') or (m.get('model') or '<').startswith('<'):
        return None
    w1h = (u.get('cache_creation') or {}).get('ephemeral_1h_input_tokens', 0)
    w5m = (u.get('cache_creation') or {}).get('ephemeral_5m_input_tokens', u.get('cache_creation_input_tokens', 0) - w1h)
    day = datetime.fromisoformat(e['timestamp']).astimezone().date().isoformat()
    return [f"{m['id']}:{e.get('requestId', '')}", e['timestamp'], day, m['model'], u.get('speed') or 'standard',
            u.get('input_tokens', 0), u.get('output_tokens', 0), w5m, w1h, u.get('cache_read_input_tokens', 0)]


def send(rows):
    req = urllib.request.Request(URL, json.dumps(rows).encode(), {
        'Authorization': 'Bearer ' + os.environ['TOKENS_KEY'], 'Content-Type': 'application/json',
        'User-Agent': 'tokens-push'})  # Cloudflare answers 403 to the default Python-urllib agent
    urllib.request.urlopen(req, timeout=60).read()


def main():
    try:
        old = json.load(open(STATE))
    except (OSError, ValueError):
        old = {}
    rows, new = [], {}
    for path in glob.glob(ROOT + '/**/*.jsonl', recursive=True):
        start = old.get(path, 0)
        if os.path.getsize(path) < start:
            start = 0
        with open(path, 'rb') as f:
            f.seek(start)
            data = f.read()
        end = data.rfind(b'\n') + 1  # leave a half-written last line for the next run
        rows += filter(None, map(parse, data[:end].decode('utf-8', 'replace').splitlines()))
        new[path] = start + end
    for i in range(0, len(rows), 2000):
        send(rows[i:i + 2000])
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + '.tmp', 'w') as f:
        json.dump(new, f)
    os.replace(STATE + '.tmp', STATE)
    if rows:
        print(f'sent {len(rows)} rows')


if __name__ == '__main__':
    main()
