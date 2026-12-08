#!/usr/bin/env python3
"""Token counter: stores Claude Code usage rows sent by push.py and serves the page."""
import hashlib
import hmac
import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = os.environ.get('DB', '/data/tokens.db')
KEY_SHA256 = os.environ['INGEST_KEY_SHA256'].strip().lower()  # sha256 hex of the key push.py sends
PORT = int(os.environ.get('PORT', 8000))
HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = open(os.path.join(HERE, 'index.html'), 'rb').read()
# One file per language, lang/<code>.json; json.loads fails startup on a broken file.
LANGS = {f[:-5]: open(os.path.join(HERE, 'lang', f), 'rb').read() for f in sorted(os.listdir(os.path.join(HERE, 'lang')))
         if f.endswith('.json')}
LANG_NAMES = json.dumps({code: json.loads(body)['name'] for code, body in LANGS.items()}).encode()
START = '2026-12-01'  # first day counted; older usage is dropped and never stored
NUMS = ('input', 'output', 'cache_write_5m', 'cache_write_1h', 'cache_read')

# API list prices, $ per million tokens: input, output, cache-read multiplier.
# Source: https://platform.claude.com/docs/en/about-claude/pricing (checked 2026-12-08).
# Cache writes cost 1.25x input (5 min) or 2x input (1 h). Fast mode doubles every price.
# Haiku 5.5 prompts over 100K tokens cost 5x. Model ids match by longest prefix.
PRICES = {
    'claude-fable-5-2': (8, 40, .025), 'claude-mythos-5-2': (8, 40, .025),
    'claude-fable-5-1': (10, 50, .025), 'claude-mythos-5-1': (10, 50, .025),
    'claude-fable-5': (10, 50, .1), 'claude-mythos-5': (10, 50, .1),
    'claude-opus-5-5': (4, 20, .05), 'claude-opus-5': (5, 25, .1),
    'claude-opus-4-8': (5, 25, .1), 'claude-opus-4-7': (5, 25, .1),
    'claude-opus-4-6': (5, 25, .1), 'claude-opus-4-5': (5, 25, .1),
    'claude-opus-4-1': (15, 75, .1), 'claude-opus-4': (15, 75, .1),
    'claude-sonnet-5-5': (2, 10, .05), 'claude-sonnet-5': (2, 10, .1),
    'claude-sonnet-4-6': (3, 15, .1), 'claude-sonnet-4-5': (3, 15, .1), 'claude-sonnet-4': (3, 15, .1),
    'claude-haiku-5-5': (.1, .5, .1), 'claude-haiku-4-5': (1, 5, .1),
}


def cost(model, speed, long, inp, out, w5m, w1h, read):
    """Dollar cost as [input, output, cache write, cache read], or None for an unknown model."""
    k = max((k for k in PRICES if model.startswith(k)), key=len, default=None)
    if not k:
        return None
    p, o, r = PRICES[k]
    m = (2 if speed == 'fast' else 1) * (5 if long and k == 'claude-haiku-5-5' else 1) / 1e6
    return [inp * p * m, out * o * m, (w5m * 1.25 + w1h * 2) * p * m, read * p * r * m]


def query(sql, rows=None):
    c = sqlite3.connect(DB, timeout=10)
    try:
        with c:
            return c.executemany(sql, rows) if rows is not None else c.execute(sql).fetchall()
    finally:
        c.close()


query('PRAGMA journal_mode=WAL')
query(f'CREATE TABLE IF NOT EXISTS usage (id TEXT PRIMARY KEY, ts TEXT, day TEXT, model TEXT, speed TEXT, '
      f'{", ".join(n + " INTEGER" for n in NUMS)})')
query(f"DELETE FROM usage WHERE day < '{START}'")

# One API call shows up in several transcript lines; keep the largest count seen for each field.
UPSERT = (f'INSERT INTO usage VALUES ({",".join("?" * 10)}) ON CONFLICT(id) DO UPDATE SET '
          + ', '.join(f'{n}=max({n}, excluded.{n})' for n in NUMS))
SUMMARY = (f'SELECT day, model, speed, input+cache_write_5m+cache_write_1h+cache_read > 100000, '
           f'{", ".join(f"sum({n})" for n in NUMS)}, count(*) FROM usage GROUP BY 1, 2, 3, 4 ORDER BY 1')


def summary():
    out = []
    for day, model, speed, long, inp, o, w5, w1, r, n in query(SUMMARY):
        out.append({'day': day, 'model': model, 'speed': speed, 'requests': n,
                    'tokens': [inp, o, w5 + w1, r], 'cost': cost(model, speed, long, inp, o, w5, w1, r)})
    return {'rows': out, 'start': START, 'last': query('SELECT max(ts) FROM usage')[0][0]}


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, ctype='application/json'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/':
            return self.reply(200, PAGE, 'text/html; charset=utf-8')
        if path == '/lang':
            return self.reply(200, LANG_NAMES)
        if path.startswith('/lang/') and path[6:].removesuffix('.json') in LANGS:
            return self.reply(200, LANGS[path[6:].removesuffix('.json')])
        if path == '/api/usage':
            return self.reply(200, json.dumps(summary()).encode())
        self.reply(404, b'{}')

    def do_POST(self):
        if self.path != '/api/ingest':
            return self.reply(404, b'{}')
        token = self.headers.get('Authorization', '').removeprefix('Bearer ').encode()
        if not hmac.compare_digest(hashlib.sha256(token).hexdigest(), KEY_SHA256):
            return self.reply(401, b'{}')
        size = int(self.headers.get('Content-Length') or 0)
        if size > 50_000_000:
            return self.reply(413, b'{}')
        try:
            rows = [(*map(str, r[:5]), *map(int, r[5:10])) for r in json.loads(self.rfile.read(size))]
            if any(len(r) != 10 for r in rows):
                raise ValueError
        except (ValueError, TypeError):
            return self.reply(400, b'{}')
        query(UPSERT, [r for r in rows if r[2] >= START])
        self.reply(200, json.dumps({'ok': len(rows)}).encode())

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    ThreadingHTTPServer(('', PORT), Handler).serve_forever()
