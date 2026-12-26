"""One chat, one private release directory. Run with python3 -I session.py."""

import hashlib
import http.client
import importlib.util
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from types import ModuleType
from typing import Any, BinaryIO
from urllib.parse import urlencode

WINDOWS = os.name == 'nt'
ROOT = Path(__file__).absolute().parent
if WINDOWS:
    # The same folder may have a short 8.3 name.
    ROOT = ROOT.resolve()
STATE = '.session.json'
LOCK = '.lock'
DEVICE = 'https://sandbo.ru/device'
RESOURCE = 'https://sandbo.ru/mcp'
GRANT = 'urn:ietf:params:oauth:grant-type:device_code'
MAX_ZIP = 50 * 1024 * 1024
MAX_RESPONSE = 4 * 1024 * 1024
# The service answers an upload within 420 s: a big project takes minutes.
UPLOAD_SECONDS = 430
UPLOAD = re.compile(r'https://sandbo\.ru/mcp/upload/([a-zA-Z0-9_-]{43})')
Object = dict[str, Any]
PUBLIC_ERRORS = frozenset(
    {
        'project_mismatch',
        'upload_invalid',
        'upload_expired',
        'idempotency_conflict',
        'training_limit',
        'too_many_uploads',
        'quota_exhausted',
        'apps_limit',
        'repo_not_verified',
        'check_in_progress',
        'busy',
        'rate_limited',
        'service_unavailable',
        'login_required',
        'auth_required',
        'invalid_arguments',
        'check_failed',
        'expired_token',
        'access_denied',
        'invalid_grant',
        'not_found',
        'upload_unknown',
    }
)


class ServiceError(Exception):
    """Only locally selected identifiers and bounded integers reach stderr."""

    def __init__(self, status: int, data: Object, retry: str = '') -> None:
        code = data.get('error')
        self.details: Object = {
            'status': status,
            'error': code
            if isinstance(code, str) and code in PUBLIC_ERRORS
            else 'request_failed',
        }
        if re.fullmatch('[0-9]{1,6}', retry):
            self.details['retry_after'] = int(retry)


def check_status(status: int, raw: bytes, retry: str = '') -> None:
    if status < 400:
        return
    try:
        data = parse(raw)
    except ValueError:
        data = {}
    if status in (401, 403, 409, 429, 503) or data.get('error') in PUBLIC_ERRORS:
        raise ServiceError(status, data, retry)


def require(ok: bool) -> None:
    if not ok:
        raise ValueError('Invalid session')


def load_verifier() -> ModuleType:
    path = ROOT / 'verify.py'
    require(not path.is_symlink() and not (ROOT / 'sandbo.pub').is_symlink())
    spec = importlib.util.spec_from_file_location('verify', path)
    if not spec or not spec.loader:
        raise ImportError
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == '__main__':
    sys.dont_write_bytecode = True
verify = load_verifier()


def request(
    method: str,
    path: str,
    headers: dict[str, str],
    body: bytes,
    timeout: float = 120,
) -> tuple[int, bytes]:
    """One direct TLS request. No environment proxy, redirect or retry."""
    conn = verify.connect(timeout)
    try:
        conn.request(method, path, body=body, headers=headers)
        with conn.getresponse() as response:
            raw = response.read(MAX_RESPONSE + 1)
            require(len(raw) <= MAX_RESPONSE and not response.length)
            check_status(response.status, raw, response.getheader('Retry-After', ''))
            return response.status, raw
    finally:
        conn.close()


def parse(raw: bytes | str) -> Object:
    data = json.loads(raw, object_pairs_hook=verify.unique)
    require(isinstance(data, dict))
    return data


def private(info: os.stat_result, mode: int) -> bool:
    """POSIX owner and mode. Windows has neither: main() checks the location."""
    return WINDOWS or (
        info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == mode
    )


def open_file(path: Path) -> BinaryIO:
    require(not path.is_symlink())
    flags = os.O_RDONLY
    # Windows lacks the last two and corrupts bytes without the first.
    for name in ('O_BINARY', 'O_NOFOLLOW', 'O_NONBLOCK'):
        flags |= getattr(os, name, 0)
    return os.fdopen(os.open(path, flags), 'rb')


def load() -> Object:
    try:
        stream = open_file(ROOT / STATE)
    except FileNotFoundError:
        return {}
    with stream:
        info = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(info.st_mode)
            and private(info, 0o600)
            and info.st_nlink == 1
            and info.st_size <= 65536
        )
        state = parse(stream.read())
        require(bool(state))
        return state


def replace(source: Path, target: Path) -> None:
    """An antivirus may hold a new file for a moment on Windows."""
    for _ in range(20 if WINDOWS else 0):
        try:
            source.replace(target)
        except PermissionError:
            time.sleep(0.1)
        else:
            return
    source.replace(target)


def save(state: Object) -> None:
    # Created with mode 0600. Windows can't replace a file that is still open.
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(verify.canonical(state))
            stream.close()
            replace(temporary, ROOT / STATE)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)


def form(path: str, **fields: str) -> tuple[int, Object]:
    status, raw = request(
        'POST',
        path,
        {'Content-Type': 'application/x-www-form-urlencoded', 'Accept-Language': 'ru'},
        urlencode({'resource': RESOURCE, **fields}).encode(),
    )
    return status, parse(raw)


def login() -> Object:
    verify.verify(RESOURCE, 'ru')
    status, body = request(
        'POST',
        '/oauth/register',
        {'Content-Type': 'application/json', 'Accept-Language': 'ru'},
        verify.canonical(
            {
                'client_name': 'Sandbo temporary chat',
                'redirect_uris': ['http://127.0.0.1:8765/callback'],
                'token_endpoint_auth_method': 'none',
                'grant_types': [GRANT, 'refresh_token'],
            }
        ),
    )
    require(status == 201)
    client = parse(body)['client_id']
    require(re.fullmatch('[0-9a-f]{32}', client) is not None)
    status, data = form(
        '/oauth/device', client_id=client, scope='reports:read checks:run'
    )
    require(status == 200 and data['verification_uri'] == DEVICE)
    user = data['user_code']
    require(re.fullmatch('[BCDFGHJKLMNPQRSTVWXZ]{8}', user) is not None)
    require(data['verification_uri_complete'] == DEVICE + '?user_code=' + user)
    require(re.fullmatch('sbd_[a-zA-Z0-9_-]{43}', data['device_code']) is not None)
    save({'client_id': client, 'device_code': data['device_code']})
    return {
        'verification_uri': DEVICE,
        'verification_uri_complete': data['verification_uri_complete'],
        'user_code': user,
    }


def tokens(data: Object) -> Object:
    require(data['token_type'] == 'Bearer')
    require(re.fullmatch('sbm_[a-zA-Z0-9_-]{43}', data['access_token']) is not None)
    require(re.fullmatch('sbmr_[a-zA-Z0-9_-]{43}', data['refresh_token']) is not None)
    ttl = data['expires_in']
    require(type(ttl) is int and 0 <= ttl <= 3600)
    return {
        'access_token': data['access_token'],
        'refresh_token': data['refresh_token'],
        'expires_at': time.time() + ttl,
    }


def renew(state: Object) -> None:
    try:
        status, data = form(
            '/oauth/token',
            client_id=state['client_id'],
            refresh_token=state['refresh_token'],
            grant_type='refresh_token',
        )
        if status >= 400:
            raise ServiceError(status, data)
    except ServiceError as error:
        if error.details['error'] == 'invalid_grant':
            raise ServiceError(401, {'error': 'login_required'}) from None
        raise
    require(status == 200)
    state.update(tokens(data))
    save(state)


def exchange(state: Object) -> Object:
    status, data = form(
        '/oauth/token',
        client_id=state['client_id'],
        device_code=state['device_code'],
        grant_type=GRANT,
    )
    if status == 400 and data.get('error') in ('authorization_pending', 'slow_down'):
        return {'status': 'pending'}
    require(status == 200)
    pair = tokens(data)
    client = state['client_id']
    state.clear()
    if data.get('sandbo_guest') is True:
        state.update(pair, client_id=client)
    else:
        state['access_token'] = pair['access_token']
    save(state)
    return call(state, 'account', {})


def safe(data: Object, state: Object) -> str:
    """Reject reflected credentials, including a ticket outside its normal field."""
    text = json.dumps(data, allow_nan=False)
    require(
        not re.search(
            r'/mcp/upload/|(?:sbm|sbmr|sbd)_[a-zA-Z0-9_-]{43}|Bearer |'
            r'"(?:access_token|refresh_token|device_code|upload_url|client_secret)"\s*:',
            text,
            re.IGNORECASE,
        )
    )
    if 'ticket' in state:
        require(state['ticket']['secret'] not in text)
    return text


def ticket(data: Object, digest: str) -> Object:
    match = UPLOAD.fullmatch(data.pop('upload_url'))
    if not match:
        raise ValueError
    data.pop('curl', None)
    data.pop('upload_command', None)
    require(data.get('method', 'POST') == 'POST')
    require(re.fullmatch('[0-9a-f]{32}', data['upload_id']) is not None)
    require(re.fullmatch('[0-9a-f]{64}', digest) is not None)
    # `max_bytes` stays small for clients before 1.8.0.
    limit = data.get('upload_limit_bytes', data.get('max_bytes', MAX_ZIP))
    ttl = data.get('expires_in', 900)
    require(type(limit) is int and 0 < limit <= MAX_ZIP)
    require(type(ttl) is int and 0 < ttl <= 900)
    return {
        'secret': match[1],
        'upload_id': data['upload_id'],
        'sha256': digest,
        'limit': limit,
        'expires': time.time() + ttl,
    }


def call(state: Object, name: str, args: Object) -> Object:
    if name == 'account' and args:
        require('refresh_token' not in state and args.keys() == {'decline_renewal'})
        period = args['decline_renewal']
        require(
            isinstance(period, str)
            and re.fullmatch('[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}', period)
            is not None
        )
    if 'refresh_token' in state and time.time() >= state['expires_at']:
        renew(state)
    elif 'refresh_token' in state and name == 'account':
        # Only replay a read, never a declaration or a ZIP, on clock skew.
        try:
            return invoke(state, name, args)
        except ServiceError as error:
            if error.details['status'] != 401:
                raise
            renew(state)
    return invoke(state, name, args)


def invoke(state: Object, name: str, args: Object) -> Object:
    require(all(isinstance(value, str) for value in args.values()))
    digest = ''
    if name == 'start_upload':
        if state['declarations_enabled'] is True:
            require(args['ownership'] == 'declared-v1')
            digest = args['sha256']
        else:
            require(state['declarations_enabled'] is False)
            require(not {'ownership', 'sha256', 'repo_name'}.intersection(args))
            digest = args.pop('local_sha256')
        require(re.fullmatch('[0-9a-f]{64}', digest) is not None)
    status, raw = request(
        'POST',
        '/mcp',
        {
            'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream',
            'Accept-Language': 'ru',
            'Authorization': 'Bearer ' + state['access_token'],
            'MCP-Protocol-Version': '2025-06-18',
        },
        verify.canonical(
            {
                'jsonrpc': '2.0',
                'id': 'chat',
                'method': 'tools/call',
                'params': {'name': name, 'arguments': args},
            }
        ),
    )
    check_status(status, raw)
    require(status == 200)
    rpc = verify.parse(raw, {'jsonrpc', 'id', 'result'})
    require(rpc['jsonrpc'] == '2.0' and rpc['id'] == 'chat')
    result = rpc['result']
    data = result['structuredContent']
    if (
        isinstance(data, dict)
        and result['isError'] is True
        and data.get('error') in PUBLIC_ERRORS
    ):
        raise ServiceError(status, data)
    require(isinstance(data, dict) and bool(data) and result['isError'] is False)
    require('error' not in data)
    if name == 'account':
        require(type(data['declarations_enabled']) is bool)
        if data.get('mode') != 'guest' and 'refresh_token' in state:
            (ROOT / STATE).unlink(missing_ok=True)
            raise ServiceError(401, {'error': 'login_required'})
        state['declarations_enabled'] = data['declarations_enabled']
    elif name in ('start_upload', 'training_project'):
        if name == 'training_project':
            digest = data['sha256']
        elif 'ownership' in args:
            require(data['declaration']['snapshot'] == digest)
        pending = ticket(data, digest)
        safe(data, state)
        state['ticket'] = pending
    safe(data, state)
    if name in ('account', 'start_upload', 'training_project'):
        save(state)
    return data


def upload(state: Object, path: str) -> Object:
    pending = state['ticket']
    secret = pending['secret']
    require(re.fullmatch('[a-zA-Z0-9_-]{43}', secret) is not None)
    if time.time() >= pending['expires']:
        raise ServiceError(410, {'error': 'upload_expired'})
    with open_file(Path(path)) as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode))
        require(0 < info.st_size <= pending['limit'] <= MAX_ZIP)
        body = stream.read(info.st_size + 1)
    require(len(body) == info.st_size)
    require(hashlib.sha256(body).hexdigest() == pending['sha256'])
    try:
        status, raw = request(
            'POST',
            '/mcp/upload/' + secret,
            {
                'Content-Type': 'application/zip',
                'Idempotency-Key': pending['upload_id'],
            },
            body,
            UPLOAD_SECONDS,
        )
    except OSError, http.client.HTTPException:
        # The check may be running: its result is known to `upload_status` only.
        raise ServiceError(504, {'error': 'upload_unknown'}) from None
    if status in (502, 504):
        raise ServiceError(504, {'error': 'upload_unknown'})
    check_status(status, raw)
    require(status in (200, 202))
    data = parse(raw)
    require(data['upload_id'] == pending['upload_id'])
    require(data['status'] == ('done' if status == 200 else 'running'))
    del state['ticket']
    save(state)
    return {'upload_id': pending['upload_id'], 'status': data['status']}


def run(argv: list[str], state: Object) -> Object:
    match argv:
        case ['login']:
            require(not state)
            return login()
        case ['account']:
            if 'access_token' not in state:
                return exchange(state)
            return call(state, 'account', {})
        case ['call', name]:
            # Bytes: the console encoding differs, PowerShell may add a BOM.
            raw = sys.stdin.buffer.read(65537)
            require(len(raw) <= 65536)
            return call(state, name, parse(raw.decode('utf-8-sig')))
        case ['upload', path]:
            return upload(state, path)
        case ['close']:
            (ROOT / STATE).unlink(missing_ok=True)
            return {'status': 'closed'}
        case _:
            raise ValueError


def main(argv: list[str] | None = None) -> int:
    try:
        require(ROOT.resolve() == ROOT)
        require(private(ROOT.stat(), 0o700))
        # Other users can't read a profile, unlike a folder in the disk root.
        if WINDOWS and not ROOT.is_relative_to(Path.home().resolve()):
            print('Move the client into your user profile.', file=sys.stderr)
            return 1
        # One command at a time. The system drops this lock even after a crash.
        with closing(sqlite3.connect(ROOT / LOCK, timeout=0)) as lock:
            lock.execute('BEGIN EXCLUSIVE')
            state = load()
            print(safe(run(sys.argv[1:] if argv is None else argv, state), state))
    except ServiceError as exc:
        print(json.dumps(exc.details), file=sys.stderr)
        return 1
    except (
        KeyboardInterrupt,
        LookupError,
        OSError,
        OverflowError,
        RuntimeError,
        TypeError,
        ValueError,
        http.client.HTTPException,
        sqlite3.Error,
    ):
        # Never interpolate HTTP errors, local paths, argv or server text.
        print('Sandbo session failed.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
