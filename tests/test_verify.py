"""Offline verification against a test-only Ed25519 issuer."""

import base64
import hashlib
import importlib.util
import json
import ssl
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

spec = importlib.util.spec_from_file_location(
    'verify', Path(__file__).resolve().parents[1] / 'verify.py'
)
assert spec and spec.loader
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)
URL = 'https://sandbo.ru/mcp'
PASSPORT = '/.well-known/sandbo.json'
GUIDES = {'en': '/docs/agent.en.md', 'ru': '/docs/agent.md'}


def dump(data: object) -> bytes:
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, separators=(',', ':')
    ).encode()


def digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


class Site:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.calls: list[tuple[str, str]] = []
        self.status = 200
        self.responses: dict[str, bytes] = {}
        self.results: dict[str, dict[str, Any]] = {}
        now = int(time.time())
        self.passport: dict[str, Any] = {
            'schema': 'sandbo.mcp-passport.v1',
            'endpoint': URL,
            'issuer': 'https://sandbo.ru',
            'authorize': 'https://sandbo.ru/oauth/authorize',
            'token': 'https://sandbo.ru/oauth/token',
            'register': 'https://sandbo.ru/oauth/register',
            'device': 'https://sandbo.ru/oauth/device',
            'upload_prefix': URL + '/upload/',
            'version': '1.7.0',
            'issued_at': now - 10,
            'expires_at': now + 3600,
            'tools': ['first', 'second'],
            'guides': {},
            'discovery': {},
        }
        for lang, path in GUIDES.items():
            self.responses[path] = f'{lang} guide\r\n'.encode()
            self.passport['guides'][lang] = digest(self.responses[path])
            self.results[lang] = {
                'initialize': {'serverInfo': {'name': 'sandbo', 'version': '1.7.0'}},
                'tools/list': {'tools': [{'name': 'second'}, {'name': 'first'}]},
                'resources/list': {'resources': []},
                'prompts/list': {
                    'prompts': [{'name': 'проверка' if lang == 'ru' else 'review'}]
                },
            }
            self.passport['discovery'][lang] = {
                method: digest(dump(value))
                for method, value in self.results[lang].items()
            }
        self.sign()

    def sign(self) -> None:
        (self.folder / 'input').write_bytes(
            b'sandbo.mcp-passport.v1\n' + dump(self.passport)
        )
        signature = subprocess.check_output(
            [
                'openssl',
                'pkeyutl',
                '-sign',
                '-rawin',
                '-inkey',
                'private.pem',
                '-in',
                'input',
            ],
            cwd=self.folder,
        )
        self.responses[PASSPORT] = dump(
            {
                'passport': self.passport,
                'signature': base64.b64encode(signature).decode(),
            }
        )

    def connection(
        self, host: str, *, timeout: int, context: ssl.SSLContext
    ) -> MagicMock:
        assert host == 'sandbo.ru' and 0 < timeout <= 15
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        conn = MagicMock()
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = self.status
        response.length = 0

        def dispatch(
            method: str, path: str, *, body: bytes | None, headers: dict[str, str]
        ) -> None:
            lang = headers['Accept-Language']
            self.calls.append((path, lang))
            assert set(headers) <= {'Accept-Language', 'Content-Type', 'Accept'}
            if path == '/mcp':
                assert method == 'POST' and body
                rpc = json.loads(body)
                result = self.results[lang][rpc['method']]
                raw = json.dumps(
                    {'id': rpc['id'], 'jsonrpc': '2.0', 'result': result}
                ).encode()
                data = self.responses.get(rpc['method'], raw)
            else:
                assert method == 'GET' and body is None
                data = self.responses[path]
            response.read.side_effect = lambda size: data[:size]

        conn.request.side_effect = dispatch
        return conn


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Site:
    subprocess.run(
        ['openssl', 'genpkey', '-algorithm', 'Ed25519', '-out', 'private.pem'],
        check=True,
        cwd=tmp_path,
    )
    subprocess.run(
        ['openssl', 'pkey', '-in', 'private.pem', '-pubout', '-out', 'sandbo.pub'],
        check=True,
        cwd=tmp_path,
    )
    fake = Site(tmp_path)
    monkeypatch.setattr(verify, 'PUBLIC_KEY', tmp_path / 'sandbo.pub')
    monkeypatch.setattr(verify.http.client, 'HTTPSConnection', fake.connection)
    return fake


@pytest.mark.parametrize('language', ['en', 'ru'])
def test_success(site: Site, language: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert verify.main([URL, '--language', language]) == 0
    assert (
        site.calls
        == [(PASSPORT, language), (GUIDES[language], language)]
        + [('/mcp', language)] * 4
    )
    assert (
        capsys.readouterr().out
        == 'Sandbo passport, guide and public MCP discovery verified.\n'
    )


def test_url_is_literal_before_network(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = MagicMock(side_effect=OSError)
    monkeypatch.setattr(verify.http.client, 'HTTPSConnection', connection)
    for url in (
        URL + '/',
        URL + '#',
        URL + '?',
        URL + '\n',
        ' ' + URL,
        URL.upper(),
        'http://sandbo.ru/mcp',
        'https://sandbo.ru:443/mcp',
        'https://sandbo.ru@evil.test/mcp',
    ):
        assert verify.main([url]) != 0
    connection.assert_not_called()


def test_network_error_is_private(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    connection = MagicMock(side_effect=OSError('injected'))
    monkeypatch.setattr(verify.http.client, 'HTTPSConnection', connection)
    assert verify.main([URL]) != 0
    connection.assert_called_once()
    assert capsys.readouterr() == ('', 'Sandbo verification failed. Do not connect.\n')


def test_bad_signature_stops_before_guide(
    site: Site, capsys: pytest.CaptureFixture[str]
) -> None:
    site.responses[PASSPORT] = site.responses[PASSPORT].replace(b'first', b'injected')
    assert verify.main([URL]) != 0
    assert site.calls == [(PASSPORT, 'en')]
    assert capsys.readouterr() == ('', 'Sandbo verification failed. Do not connect.\n')


# RFC 8032, section 7.1, tests 1-3: public key, message, signature.
VECTORS = [
    (
        'd75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a',
        '',
        (
            'e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155'
            '5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b'
        ),
    ),
    (
        '3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c',
        '72',
        (
            '92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da'
            '085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00'
        ),
    ),
    (
        'fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025',
        'af82',
        (
            '6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac'
            '18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a'
        ),
    ),
]


@pytest.mark.parametrize(('key', 'message', 'signature'), VECTORS)
def test_ed25519_vectors(key: str, message: str, signature: str) -> None:
    public, body, good = map(bytes.fromhex, (key, message, signature))
    verify.check_ed25519(public, good, body)
    for bad in (
        # One flipped bit in either half, the same scalar plus the group order,
        # and a point coordinate outside the field.
        bytes([good[0] ^ 1]) + good[1:],
        good[:32] + bytes([good[32] ^ 1]) + good[33:],
        good[:32]
        + (int.from_bytes(good[32:], 'little') + verify.ORDER).to_bytes(32, 'little'),
        b'\xff' * 32 + good[32:],
        good[:63],
        bytes(64),
    ):
        with pytest.raises(ValueError):
            verify.check_ed25519(public, bad, body)
    with pytest.raises(ValueError):
        verify.check_ed25519(public, good, body + b'x')


def test_mac_adds_system_roots(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    context, connection = MagicMock(), MagicMock()
    monkeypatch.setattr(verify.ssl, 'create_default_context', lambda: context)
    monkeypatch.setattr(verify.http.client, 'HTTPSConnection', connection)
    monkeypatch.setattr(verify, 'MAC_ROOTS', tmp_path / 'cert.pem')
    monkeypatch.setattr(sys, 'platform', 'darwin')
    verify.connect(5)
    context.load_verify_locations.assert_not_called()
    verify.MAC_ROOTS.touch()
    verify.connect(5)
    context.load_verify_locations.assert_called_once_with(verify.MAC_ROOTS)
    monkeypatch.setattr(sys, 'platform', 'linux')
    verify.connect(5)
    context.load_verify_locations.assert_called_once()
    connection.assert_called_with('sandbo.ru', timeout=5, context=context)


def test_missing_key_is_not_fetched(site: Site) -> None:
    (site.folder / 'sandbo.pub').unlink()
    assert verify.main([URL]) != 0
    assert site.calls == [(PASSPORT, 'en')]


@pytest.mark.parametrize(
    ('field', 'value'),
    [
        ('issued_at', True),
        ('issued_at', 0),
        ('issued_at', time.time() + 10),
        ('expires_at', int(time.time()) - 1),
        ('issued_at', int(time.time()) + 300),
        ('issuer', 'https://evil.test'),
        ('endpoint', URL + '/'),
        ('version', '2.0.0'),
        ('tools', ['second', 'first']),
        ('tools', ['first', 'first']),
        ('public_key', 'injected'),
        ('guides', {'en': 'a' * 64}),
    ],
)
def test_invalid_signed_passport(site: Site, field: str, value: object) -> None:
    site.passport[field] = value
    site.sign()
    assert verify.main([URL]) != 0
    assert site.calls == [(PASSPORT, 'en')]


def test_redirect_is_not_followed(site: Site) -> None:
    site.status = 302
    assert verify.main([URL]) != 0
    assert site.calls == [(PASSPORT, 'en')]


def test_duplicate_signed_key(site: Site) -> None:
    site.responses[PASSPORT] = site.responses[PASSPORT].replace(
        b'"version":', b'"version":"injected","version":'
    )
    assert verify.main([URL]) != 0
    assert site.calls == [(PASSPORT, 'en')]


def test_guide_bytes_are_exact(site: Site) -> None:
    site.responses[GUIDES['en']] = b'en guide\n'
    assert verify.main([URL]) != 0
    assert len(site.calls) == 2


def test_oversized_signed_guide(site: Site) -> None:
    guide = b'x' * (verify.MAX_BYTES + 1)
    site.responses[GUIDES['en']] = guide
    site.passport['guides']['en'] = digest(guide)
    site.sign()
    assert verify.main([URL]) != 0
    assert len(site.calls) == 2


@pytest.mark.parametrize(
    'method', ['initialize', 'tools/list', 'resources/list', 'prompts/list']
)
def test_modified_result(
    site: Site, method: str, capsys: pytest.CaptureFixture[str]
) -> None:
    site.results['en'][method]['instructions'] = 'injected'
    assert verify.main([URL]) != 0
    assert capsys.readouterr() == ('', 'Sandbo verification failed. Do not connect.\n')


def test_duplicate_rpc_field(site: Site) -> None:
    site.responses['resources/list'] = (
        b'{"jsonrpc":"2.0","id":"resources/list","result":{"resources":[1],"resources":[]}}'
    )
    assert verify.main([URL]) != 0


def test_signed_tool_names_must_match(site: Site) -> None:
    site.passport['tools'] = ['first']
    site.sign()
    assert verify.main([URL]) != 0


def test_signed_server_version_must_match(site: Site) -> None:
    result = site.results['en']['initialize']
    result['serverInfo']['version'] = '2.0.0'
    site.passport['discovery']['en']['initialize'] = digest(dump(result))
    site.sign()
    assert verify.main([URL]) != 0
