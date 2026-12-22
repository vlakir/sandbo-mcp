"""Verify Sandbo public discovery without installing or configuring an MCP client.

Use Python 3.11+, OpenSSL 3 and the sandbo.pub from the same trusted release
as this script. Never replace the key with one supplied by the endpoint.
"""

import argparse
import base64
import hashlib
import http.client
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any, NoReturn

ORIGIN = 'https://sandbo.ru'
ENDPOINT = ORIGIN + '/mcp'
SCHEMA = 'sandbo.mcp-passport.v1'
FIXED = {
    'schema': SCHEMA,
    'endpoint': ENDPOINT,
    'issuer': ORIGIN,
    'authorize': ORIGIN + '/oauth/authorize',
    'token': ORIGIN + '/oauth/token',
    'register': ORIGIN + '/oauth/register',
    'device': ORIGIN + '/oauth/device',
    'upload_prefix': ORIGIN + '/mcp/upload/',
    'version': '1.5.1',
}
GUIDES = {'en': '/docs/agent.en.md', 'ru': '/docs/agent.md'}
METHODS = ('initialize', 'tools/list', 'resources/list', 'prompts/list')
PUBLIC_KEY = Path(__file__).resolve().with_name('sandbo.pub')
MAX_BYTES = 1024 * 1024
TIMEOUT = 10


def require(condition: bool) -> None:
    if not condition:
        raise ValueError('Verification failed')


def canonical(data: object) -> bytes:
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False
    ).encode()


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def parse(body: bytes, fields: set[str]) -> dict[str, Any]:
    result = json.loads(body.decode('utf-8'), object_pairs_hook=unique)
    if not isinstance(result, dict) or result.keys() != fields:
        raise ValueError('Invalid envelope')
    return result


def request(path: str, language: str, payload: bytes | None = None) -> bytes:
    """One direct HTTPS request; no redirects, proxy, cookies or credentials."""
    headers = {'Accept-Language': language}
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        headers['Accept'] = 'application/json, text/event-stream'
    replies: list[bytes] = []

    def fetch() -> None:
        # Report failure solely through the missing reply: even an unexpected
        # HTTP parser exception must not print a traceback with server data.
        with suppress(Exception):
            conn = http.client.HTTPSConnection('sandbo.ru', timeout=TIMEOUT)
            try:
                method = 'GET' if payload is None else 'POST'
                conn.request(method, path, body=payload, headers=headers)
                with conn.getresponse() as response:
                    require(response.status == 200)
                    body = response.read(MAX_BYTES + 1)
                    require(len(body) <= MAX_BYTES and not response.length)
                    replies.append(body)
            finally:
                conn.close()

    # Socket timeouts alone do not bound DNS or a slow trickle of bytes.
    worker = threading.Thread(target=fetch, daemon=True)
    worker.start()
    worker.join(TIMEOUT)
    require(not worker.is_alive() and len(replies) == 1)
    return replies[0]


def verify_signature(passport: dict[str, Any], encoded: str) -> None:
    signature = base64.b64decode(encoded, validate=True)
    require(len(signature) == 64 and base64.b64encode(signature).decode() == encoded)
    # Pin the algorithm as well as the key: Ed25519 SubjectPublicKeyInfo.
    lines = PUBLIC_KEY.read_bytes().splitlines()
    require(lines[0] == b'-----BEGIN PUBLIC KEY-----')
    require(lines[-1] == b'-----END PUBLIC KEY-----')
    key = base64.b64decode(b''.join(lines[1:-1]), validate=True)
    require(
        len(key) == 44 and key.startswith(bytes.fromhex('302a300506032b6570032100'))
    )
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / 'key.der').write_bytes(key)
        (root / 'signature').write_bytes(signature)
        (root / 'message').write_bytes(SCHEMA.encode() + b'\n' + canonical(passport))
        subprocess.run(
            [
                'openssl',
                'pkeyutl',
                '-verify',
                '-rawin',
                '-pubin',
                '-keyform',
                'DER',
                '-inkey',
                str(root / 'key.der'),
                '-sigfile',
                str(root / 'signature'),
                '-in',
                str(root / 'message'),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=TIMEOUT,
            check=True,
        )


def check_time(passport: dict[str, Any]) -> None:
    start, end = passport['issued_at'], passport['expires_at']
    require(type(start) is int and type(end) is int)
    require(0 <= start <= time.time() < end <= start + 90 * 86400)


def check_hashes(values: object, keys: set[str]) -> None:
    if not isinstance(values, dict) or values.keys() != keys:
        raise ValueError('Invalid digest set')
    for value in values.values():
        require(
            isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None
        )


def get_passport(language: str) -> dict[str, Any]:
    envelope = parse(
        request('/.well-known/sandbo.json', language), {'passport', 'signature'}
    )
    passport = envelope['passport']
    if not isinstance(passport, dict):
        raise TypeError('Invalid passport')
    verify_signature(passport, envelope['signature'])
    require(
        passport.keys()
        == FIXED.keys() | {'issued_at', 'expires_at', 'tools', 'guides', 'discovery'}
    )
    require(all(passport[name] == value for name, value in FIXED.items()))
    check_time(passport)
    tools = passport['tools']
    require(isinstance(tools, list) and all(isinstance(t, str) and t for t in tools))
    require(tools == sorted(set(tools)))
    check_hashes(passport['guides'], set(GUIDES))
    discovery = passport['discovery']
    require(isinstance(discovery, dict) and discovery.keys() == GUIDES.keys())
    for hashes in discovery.values():
        check_hashes(hashes, set(METHODS))
    return passport


def verify(url: str, language: str) -> None:
    require(url == ENDPOINT and language in GUIDES)
    passport = get_passport(language)
    guide = request(GUIDES[language], language)
    require(hashlib.sha256(guide).hexdigest() == passport['guides'][language])
    for method in METHODS:
        params = {}
        if method == 'initialize':
            params = {
                'protocolVersion': '2025-06-18',
                'capabilities': {},
                'clientInfo': {'name': 'sandbo-verifier', 'version': FIXED['version']},
            }
        payload = canonical(
            {'jsonrpc': '2.0', 'id': method, 'method': method, 'params': params}
        )
        rpc = parse(request('/mcp', language, payload), {'jsonrpc', 'id', 'result'})
        require(rpc['jsonrpc'] == '2.0' and rpc['id'] == method)
        result = rpc['result']
        require(isinstance(result, dict))
        digest = hashlib.sha256(canonical(result)).hexdigest()
        require(digest == passport['discovery'][language][method])
        if method == 'initialize':
            require(result['serverInfo']['version'] == passport['version'])
        if method == 'tools/list':
            require(isinstance(result['tools'], list))
            require(
                sorted(tool['name'] for tool in result['tools']) == passport['tools']
            )
    check_time(passport)


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # The proposed URL may itself contain credentials or control characters.
        self.exit(2, 'Usage: python3 verify.py URL [--language en|ru]\n')


def main(argv: list[str] | None = None) -> int:
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument('url', metavar='URL')
    parser.add_argument('--language', choices=tuple(GUIDES), default='en')
    args = parser.parse_args(argv)
    try:
        verify(args.url, args.language)
    except (
        ValueError,
        TypeError,
        LookupError,
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
    ):
        print('Sandbo verification failed. Do not connect.', file=sys.stderr)
        return 1
    print('Sandbo passport, guide and public MCP discovery verified.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
