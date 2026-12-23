"""Local test client with explicit TLS trust and no credential logging."""
import json
from pathlib import Path
import ssl
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = {}
for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
    if line.strip() and not line.lstrip().startswith('#'):
        key, value = line.split('=', 1)
        SETTINGS[key] = value
CONTEXT = ssl.create_default_context(cafile=str(ROOT/'certs/server.crt'))
HEADERS = {'Authorization': 'Bearer '+SETTINGS['ASSISTANT_API_TOKEN']}
BASE = 'https://127.0.0.1:8443'


def request(method, route, value=None, authenticated=True):
    headers = dict(HEADERS) if authenticated else {}
    if value is not None:
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(BASE+route, data=json.dumps(value, ensure_ascii=False).encode() if value is not None else None,
                                 headers=headers, method=method)
    return urllib.request.urlopen(req, context=CONTEXT, timeout=240)


def api(method, route, value=None):
    with request(method, route, value) as response:
        return json.load(response)
