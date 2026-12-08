#!/usr/bin/env python3
"""Self-check, run `python3 test.py`: transcript parsing, prices, ingest auth, upsert and the summary API."""
import hashlib, json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request

os.environ['INGEST_KEY_SHA256'] = hashlib.sha256(b'k').hexdigest()
tmp = tempfile.mkdtemp()
os.environ['DB'] = tmp + '/t.db'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import push, server  # noqa: E402

line = json.dumps({'type': 'assistant', 'requestId': 'req1', 'timestamp': '2026-12-08T10:00:00.000Z', 'message': {
    'id': 'msg1', 'model': 'claude-opus-5-5', 'usage': {
        'input_tokens': 10, 'output_tokens': 5, 'cache_creation_input_tokens': 300, 'cache_read_input_tokens': 1000,
        'cache_creation': {'ephemeral_5m_input_tokens': 100, 'ephemeral_1h_input_tokens': 200}, 'speed': 'standard'}}})
row = push.parse(line)
assert row[0] == 'msg1:req1' and row[3:] == ['claude-opus-5-5', 'standard', 10, 5, 100, 200, 1000], row
assert push.parse('{"type":"user"}') is None

# Opus 5.5: $4 in, $20 out, 5m write $5, 1h write $8, read $0.20 per MTok
M = 1_000_000
got = server.cost('claude-opus-5-5', 'standard', 0, M, M, M, M, M)
assert all(abs(a - b) < 1e-9 for a, b in zip(got, [4, 20, 5 + 8, .2])), got
assert server.cost('claude-opus-5-5', 'fast', 0, M, 0, 0, 0, 0)[0] == 8
assert server.cost('claude-haiku-5-5', 'standard', 1, M, 0, 0, 0, 0)[0] == .5
assert server.cost('claude-haiku-4-5-20251001', 'standard', 0, M, 0, 0, 0, 0)[0] == 1
assert server.cost('gpt-9', 'standard', 0, 1, 1, 1, 1, 1) is None

with socket.socket() as s:
    s.bind(('', 0))
    port = s.getsockname()[1]
proc = subprocess.Popen([sys.executable, 'server.py'], env={**os.environ, 'PORT': str(port), 'DB': tmp + '/s.db'},
                        cwd=os.path.dirname(os.path.abspath(__file__)))
url = f'http://127.0.0.1:{port}'


def post(rows, key='k'):
    req = urllib.request.Request(url + '/api/ingest', json.dumps(rows).encode(), {'Authorization': 'Bearer ' + key})
    try:
        return urllib.request.urlopen(req).status
    except urllib.error.HTTPError as e:
        return e.code


try:
    for _ in range(50):
        try:
            urllib.request.urlopen(url + '/')
            break
        except OSError:
            time.sleep(.1)
    assert post([row], key='wrong') == 401
    assert post([['x']]) == 400
    partial = row[:6] + [1] + row[7:]  # same call, earlier line with a lower output count
    assert post([partial]) == 200 and post([row]) == 200 and post([partial]) == 200
    assert post([['old:1', row[1], '2026-11-30'] + row[3:]]) == 200  # before START: ignored
    assert len(rows := json.load(urllib.request.urlopen(url + '/api/usage'))['rows']) == 1 and rows[0]['tokens'] == [10, 5, 300, 1000] and rows[0]['requests'] == 1, rows
    names = json.load(urllib.request.urlopen(url + '/lang'))
    keys = set(json.load(urllib.request.urlopen(url + '/lang/en.json')))
    for code in names:  # every language file must map the same text keys as English
        assert set(json.load(urllib.request.urlopen(f'{url}/lang/{code}.json'))) == keys, code
    assert 'no' in names
    svg = urllib.request.urlopen(url + '/badge').read().decode()
    assert svg.startswith('<svg') and '1,315<tspan' in svg and 'since 1 Dec 2026' in svg and 'cache' not in svg, svg
    page = urllib.request.urlopen(url + '/').read().decode()
    assert 'og:image" content="https://127.0.0.1' in page and '1,315 tokens' in page, page[:800]
    if shutil.which('rsvg-convert'):
        assert urllib.request.urlopen(url + '/badge.png').read().startswith(b'\x89PNG')
    print('ok')
finally:
    proc.terminate()
