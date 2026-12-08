#!/usr/bin/env python3
"""Token counter: stores Claude Code usage rows sent by push.py and serves the page."""
import datetime
import hashlib
import hmac
import html
import json
import os
import sqlite3
import subprocess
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


# Claude mark from simple-icons (CC0), brand color #D97757.
LOGO = 'm4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z'


SINCE = datetime.date.fromisoformat(START).strftime('%-d %b %Y')


def totals():
    """All-time tokens and dollar cost."""
    rows = summary()['rows']
    return sum(sum(r['tokens']) for r in rows), sum(sum(r['cost'] or [0]) for r in rows)


def badge():
    """SVG card with the running total, for embedding in a GitHub README."""
    t, usd = totals()
    font = "Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="500" height="142" viewBox="0 0 500 142" font-family="{font}">
<rect x=".5" y=".5" width="499" height="141" rx="14" fill="#000" stroke="#262626"/>
<path transform="translate(24 20) scale(.95)" fill="#D97757" d="{LOGO}"/>
<text x="56" y="38" font-size="15" font-weight="600" fill="#fff">Claude Code</text>
<text x="476" y="38" font-size="12" fill="#8b8f98" text-anchor="end">since {SINCE}</text>
<text x="24" y="90" font-size="38" font-weight="700" fill="#fff">{t:,}<tspan font-size="16" font-weight="400" fill="#8b8f98" dx="10">tokens</tspan></text>
<text x="24" y="118" font-size="16" fill="#8b8f98"><tspan fill="#D97757" font-weight="600">${usd:,.2f}</tspan> at API prices</text>
</svg>'''.encode()


def badge_png():
    """The badge as a 2x PNG: Discord and other chat apps do not show SVG."""
    return subprocess.run(['rsvg-convert', '--zoom', '2'], input=badge(), capture_output=True, check=True).stdout


def meta(host):
    """OpenGraph tags, so a pasted link shows the badge as a large image in Discord."""
    t, usd = totals()
    site = 'https://' + html.escape(host or 'localhost', quote=True)
    desc = f'{t:,} tokens · ${usd:,.2f} at API prices · since {SINCE}'
    return (f'<meta property="og:title" content="Claude Code token usage">\n'
            f'<meta property="og:description" content="{desc}">\n'
            f'<meta property="og:url" content="{site}/">\n'
            f'<meta property="og:image" content="{site}/badge.png?v={t}">\n'  # new URL per total: chat apps cache images
            '<meta property="og:image:width" content="1000">\n<meta property="og:image:height" content="284">\n'
            '<meta name="twitter:card" content="summary_large_image">\n<meta name="theme-color" content="#D97757">').encode()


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
            return self.reply(200, PAGE.replace(b'<!--meta-->', meta(self.headers.get('Host'))), 'text/html; charset=utf-8')
        if path == '/lang':
            return self.reply(200, LANG_NAMES)
        if path.startswith('/lang/') and path[6:].removesuffix('.json') in LANGS:
            return self.reply(200, LANGS[path[6:].removesuffix('.json')])
        if path == '/badge':  # no .svg extension: Cloudflare would cache that and send max-age=14400
            return self.reply(200, badge(), 'image/svg+xml')
        if path == '/badge.png':
            return self.reply(200, badge_png(), 'image/png')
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
