"""One chat, one private release directory. Run with python3 -I session.py."""

import sys

# Python 3.6-3.10 can parse this file (so no __future__ annotations): they get a way out, not a SyntaxError.
if sys.version_info < (3, 11):
    sys.exit(
        '{"error": "python_too_old", "next": "This client needs Python 3.11 or newer. '
        'Look for another installed version yourself: python3.13, python3.12, py -3. '
        'If there is none, name the reason and ask the owner to choose: connect '
        'https://sandbo.ru/mcp to you permanently (no Python, changes your settings), '
        'or upload a ZIP at https://sandbo.ru/cabinet/ after free sign-up. For the '
        'ZIP, build it and show its contents. Install nothing without consent."}'
    )

import hashlib
import http.client
import importlib.util
import json
import os
import re
import sqlite3
import stat
import tempfile
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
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
CABINET = 'https://sandbo.ru/cabinet/'
FRESH = 'Unpack the client into a new private folder'
SEPARATELY = (
    'Exclude .git, dependencies, builds, media and data dumps. If it is still too '
    'big, offer the owner to check the most important part first; an account can '
    'check parts as separate projects, each spends a check. A changed ZIP is a new '
    'version: show its contents and get every consent again.'
)
AGAIN = (
    'Run account once. If it repeats, ask the owner once: open the browser and '
    'approve access again? On yes, run close, then login.'
)
# A guest gets 403 from the list tools, so they are never the only way.
RESULT = (
    'Read upload_status, then report. An account can also read projects and reports; '
    'a guest cannot.'
)
WAIT = (
    'Wait retry_after seconds, or two minutes without it. Before repeating a check: '
    + RESULT
    + ' After two repeats ask the owner once: try '
    'later, or stop here?'
)
LIMIT = (
    'Run account and follow its hint with one question to the owner. Saved reports '
    'stay available. If no plan helps, offer to continue next month.'
)
PRACTICE = 'Practice is optional: offer the owner to check their own project.'
SETTINGS = 'Read the rules with call check_settings and query, then correct the call.'
# This client is the spare way: a permanent connection comes first, then a ZIP.
OTHERWISE = (
    'ask the owner to choose: connect https://sandbo.ru/mcp to you permanently '
    '(changes your settings), or upload the ZIP at ' + CABINET + ' after free sign-up'
)
WRITE = (
    RESULT
    + ' If there is no result, repeat once. If it repeats, name this code and '
    + OTHERWISE
    + '.'
)
NEW_ZIP = (
    ' No check was spent. A new ZIP is a new version: show its contents, get every '
    'consent again and call start_upload.'
)
REBUILD = 'Build an ordinary ZIP of the project folder again.' + NEW_ZIP
INNER = 'Build the ZIP from the inner folder that holds the source code.' + NEW_ZIP
REAL_FILES = (
    'Build the ZIP with real files: zip -r without -y puts them in place of links.'
    + NEW_ZIP
)
SMALLER = SEPARATELY + ' No check was spent. Then call start_upload.'
UNCLEAR = (
    'If the reason stays unknown, tell the owner so. Check the ZIP yourself: a real '
    'ZIP and not a renamed RAR, 7z or tar, no password, no links instead of files, '
    'the source code inside, at most 50 MiB.'
    + NEW_ZIP
    + ' If a second ZIP is refused too, offer the owner to upload it at '
    + CABINET
    + ' or to write to support@sandbo.ru without the code.'
)
# Why a ZIP was refused. The service names the code in its message; the words are
# always these. The list is compared with the one of the service by a test.
ZIP_REASONS = {
    'too_large': ('The ZIP is over 50 MiB.', SMALLER),
    'unpacked_too_large': ('The ZIP unpacks to more than 250 MiB.', SMALLER),
    'too_many_entries': ('The ZIP has too many files and folders.', SMALLER),
    'too_slow': (
        (
            'The ZIP has too many files or too much data to be read in time. The same '
            'ZIP will hardly pass.'
        ),
        SMALLER,
    ),
    'too_deep': ('Folders in the ZIP nest too deep.', INNER),
    'path_too_long': ('A path in the ZIP is too long.', INNER),
    'name_too_long': (
        'A file name in the ZIP is over 255 bytes.',
        'Leave such files out or shorten the names in a copy of the project.' + NEW_ZIP,
    ),
    'not_zip': (
        'The file is not a ZIP. A new file extension does not change the format.',
        'If it is RAR, 7z or tar, unpack it. ' + REBUILD,
    ),
    'nested_only': (
        'The ZIP holds only another archive, which is not opened.',
        'Unpack the inner archive. ' + REBUILD,
    ),
    'empty': (
        'The ZIP has no project files: it is empty or has only service folders.',
        'Build it from the project root, where the source code is.' + NEW_ZIP,
    ),
    'encrypted': ('The ZIP is encrypted.', 'Build it without a password.' + NEW_ZIP),
    'multi_volume': ('The ZIP is split into volumes.', 'Build a single ZIP.' + NEW_ZIP),
    'method': (
        'The compression method of the ZIP is not supported.',
        'Use ordinary compression, for example zip -r.' + NEW_ZIP,
    ),
    'links_only': ('The ZIP has only symbolic links and no files.', REAL_FILES),
    'link': ('An entry marked as a symbolic link holds no path.', REAL_FILES),
    'special_file': (
        'The ZIP has a special file.',
        'Build it of ordinary files and folders only.' + NEW_ZIP,
    ),
    'unsafe_path': (
        'The ZIP has an unsafe path.',
        'Go to the project folder and build the ZIP there, without full paths and "..".'
        + NEW_ZIP,
    ),
    'duplicate': (
        'Names in the ZIP repeat (ignoring case and Unicode form).',
        'Keep one of such files or rename it in a copy of the project.' + NEW_ZIP,
    ),
    'file_dir_conflict': ('A file and a folder in the ZIP share a name.', REBUILD),
    'bad_name': ('A file name in the ZIP is broken.', REBUILD),
    'corrupt': ('The ZIP is damaged.', REBUILD),
    'prefix_data': ('There is foreign data before the ZIP.', REBUILD),
    'multiple_eocd': ('The file has more than one end of a ZIP.', REBUILD),
    'header_mismatch': ('Headers of a ZIP entry do not match.', REBUILD),
    'overlap': ('ZIP entries overlap.', REBUILD),
    'size_mismatch': ('A ZIP entry has another size than declared.', REBUILD),
    'crc_mismatch': ('The checksum of a ZIP entry does not match.', REBUILD),
}
ZIP_REASON = re.compile(r'(?:Код причины|Reason code): ([a-z_]{1,40})\.\Z')
# What the service may refuse with. The owner's no is final: never persuade.
PUBLIC_STEPS = {
    'access_denied': 'The owner refused access. Stop and do not ask again.',
    'apps_limit': LIMIT + ' A new version of a connected project needs no new slot.',
    'auth_required': AGAIN,
    'busy': WAIT,
    'check_failed': WRITE,
    'check_in_progress': WAIT,
    'conflict': SETTINGS,
    'critical_confirmation_required': 'Nothing changed. Read the rule with call '
    'check_settings and query, explain the risk of switching it off and wait for an '
    'explicit yes. Only then add confirm_critical.',
    'expired_token': 'The code was not approved in time. Ask the owner once: get a '
    'new code? On yes, run close, then login.',
    'finding_not_found': 'Run call findings and take a current finding_id.',
    'finding_revoked': 'The owner already replaced this key. Take the next finding.',
    'idempotency_conflict': 'Another ZIP was already sent to this address. Read '
    'upload_status. For this version get consent and call start_upload again.',
    'insufficient_scope': 'A guest can check a ZIP and read its report. For anything '
    'else ask the owner once: open https://sandbo.ru/oauth/guest and keep the project '
    'in a free account? On yes, run close, then login.',
    'invalid_arguments': 'Check the arguments against docs/agent.md in this folder. '
    'Take IDs from account, start_upload or upload_status; an account can also take '
    'them from projects and reports, a guest cannot.',
    'invalid_grant': AGAIN,
    'invalid_url': 'Take the exact GitHub or GitFlic address from the owner. For a '
    'private repository or another host offer a ZIP through start_upload.',
    'login_required': AGAIN,
    'not_found': 'Take current IDs from account or upload_status; an account can also '
    'take them from projects and reports, a guest cannot. If the item is missing, ask '
    'the owner which account it belongs to.',
    'project_mismatch': 'This ZIP does not look like the first project, so no check '
    'ran and none was spent. Do not send the same ZIP again. Compare the root and '
    'file list with the first ZIP and show the owner. A corrected ZIP needs new '
    'consent and start_upload. If it is another project, ask once: check it '
    'separately in a free account at ' + CABINET + '?',
    'quota_exhausted': LIMIT,
    'rate_limited': WAIT + ' If retry_after is longer than ten minutes, offer at once '
    'to wait or to upload the ZIP at ' + CABINET + ' after free sign-up.',
    'reason_too_long': SETTINGS,
    'repo_not_verified': 'Offer the owner to verify the repository for free with a '
    '.sandbo-verify file, or to check a ZIP through start_upload.',
    'service_unavailable': WAIT,
    'temporarily_unavailable': WAIT,
    'too_many': SETTINGS,
    'too_many_uploads': 'Finish the upload already started, or wait 15 minutes until '
    'its address expires, then call start_upload again.',
    'too_many_verdicts': 'Not marked: nothing was saved, the earlier marks stay. Do not '
    'say you marked it. Tell the owner the rest of your conclusions in the chat.',
    'training_disabled': PRACTICE,
    'training_limit': PRACTICE,
    'training_locked': PRACTICE,
    'training_unavailable': PRACTICE,
    'unavailable': PRACTICE,
    'unknown_rules': SETTINGS,
    'upload_expired': 'Read upload_status. If no check ran, call start_upload again '
    'for the same ZIP.',
    'upload_invalid': 'Read upload_status once: it may name the exact reason. '
    + UNCLEAR,
    'upload_unknown': 'Read upload_status. If it is pending, the ZIP has not arrived: '
    'run upload again. If it is running, wait two minutes and read it again.',
    'verdict_not_allowed': 'Not marked: nothing was saved, do not say you marked it. Take '
    'finding_id only from call findings with part="check" and repeat without the others.',
}
PUBLIC_ERRORS = frozenset(PUBLIC_STEPS)
ONCE_MORE = (
    'Repeat this call once. If it repeats, name this code and ' + OTHERWISE + '.'
)
PAUSE = (
    'Wait retry_after seconds, or two minutes without it, and repeat this call at '
    'most twice. Then ask the owner once: try later, or stop here?'
)
SEND_AGAIN = ' No check was spent. Call start_upload again for the same ZIP.'
# After upload_status itself: never send the agent back to the call it has made.
STATUS_STEPS = {
    'busy': PAUSE,
    'check_failed': 'The check did not finish.' + SEND_AGAIN + ' If it fails again, '
    'name this code and ' + OTHERWISE + '.',
    'check_in_progress': 'Another check was running. Wait a minute.' + SEND_AGAIN,
    'insufficient_scope': AGAIN,
    'invalid_arguments': 'Pass {"upload_id": "..."} on stdin with the value from the '
    'answer of start_upload.',
    'network_error': ONCE_MORE,
    'not_found': 'Take upload_id from the answer of start_upload. An upload of an '
    'earlier sign-in is not visible: call start_upload again for the same ZIP.',
    'rate_limited': PAUSE,
    'request_failed': ONCE_MORE,
    'service_unavailable': 'Repeat this call once in two minutes. The same answer '
    'means that there was no place for the check.' + SEND_AGAIN,
    'temporarily_unavailable': PAUSE,
    'unexpected_response': ONCE_MORE,
    'upload_expired': 'The address has expired.' + SEND_AGAIN,
    'upload_invalid': 'The service did not name a reason this client knows. ' + UNCLEAR,
}
VERDICTS_STEP = (
    'Pass {"report_id": "...", "verdicts": [{"finding_id": "...", "verdict": '
    '"confirmed"}]} on stdin, or "rejected", or "unclear": up to 50, exactly two fields each. Take '
    'finding_id from call findings with part="check". There is no field for the '
    'reason: tell it to the owner in the chat.'
)
# Failures of this program itself: a code and the next step, both fixed here.
LOCAL_STEPS = {
    'client_busy': 'Another command of this client is running. Wait for it.',
    'file_changed': 'This ZIP is not the version named in start_upload. Get every '
    'consent for this version, then call start_upload again.',
    'file_not_found': 'Pass the path of a readable ZIP file, not a link.',
    'file_too_large': SEPARATELY,
    'interrupted': 'If a ZIP was being sent, read upload_status first.',
    'invalid_arguments': 'Run account first, then check the command, the tool '
    'arguments and the JSON on stdin.',
    'login_pending': 'Run account after the owner has approved access.',
    'network_error': 'If a check may have started: ' + RESULT + ' Otherwise repeat '
    'once. If there is no network access here, ' + OTHERWISE + '.',
    'request_failed': WRITE,
    'session_damaged': FRESH + ' and run login there.',
    'session_exists': 'If access still works, run account. Otherwise run close, then '
    'login.',
    'storage_failed': 'Free some space or ' + FRESH[0].lower() + FRESH[1:] + '.',
    'unexpected_response': WRITE,
    'unsafe_folder': FRESH + ' of your own: mode 0700, no links in its path, '
    'on Windows inside the user profile.',
    'upload_not_started': 'Call start_upload first. If a ZIP was already sent, '
    'read upload_status.',
    'verification_failed': 'Do not connect. Check network access. A new release may '
    'be out: read https://sandbo.ru/docs/start.md again in a few minutes. If it '
    'repeats, offer the owner to upload the ZIP at ' + CABINET + ' after free sign-up.',
}


class LocalError(Exception):
    """A failure on this side: never a path, an argument or server text."""

    def __init__(self, code: str) -> None:
        self.details: Object = {'error': code, 'next': LOCAL_STEPS[code]}


def zip_reason(message: object) -> str:
    """The code at the end of a refusal, if this client knows it."""
    found = ZIP_REASON.search(message) if isinstance(message, str) else None
    code = found[1] if found else ''
    return code if code in ZIP_REASONS else ''


class ServiceError(Exception):
    """Only locally selected identifiers and bounded integers reach stderr."""

    def __init__(self, status: int, data: Object, retry: str = '') -> None:
        code = data.get('error')
        if not isinstance(code, str) or code not in PUBLIC_STEPS:
            known = {401: 'login_required', 413: 'upload_invalid'}
            code = known.get(status, 'request_failed')
        self.details: Object = {'status': status, 'error': code}
        self.details['next'] = PUBLIC_STEPS.get(code) or LOCAL_STEPS[code]
        reason = 'too_large' if status == 413 else zip_reason(data.get('message'))
        if code == 'upload_invalid' and reason:
            cause, advice = ZIP_REASONS[reason]
            self.details.update(reason=reason, message=cause, next=advice)
        if re.fullmatch('[0-9]{1,6}', retry):
            self.details['retry_after'] = int(retry)


def check_status(status: int, raw: bytes, retry: str = '') -> None:
    if status < 400:
        return
    try:
        data = parse(raw)
    except ValueError:
        data = {}
    if status in (401, 403, 409, 413, 429, 503) or data.get('error') in PUBLIC_ERRORS:
        raise ServiceError(status, data, retry)


def require(ok: bool) -> None:
    if not ok:
        raise ValueError('Invalid session')


def check(ok: bool, code: str) -> None:
    if not ok:
        raise LocalError(code)


@contextmanager
def step(code: str) -> Iterator[None]:
    """Name what was being done instead of repeating the exception."""
    try:
        yield
    except (LookupError, OSError, RuntimeError, TypeError, ValueError):
        raise LocalError(code) from None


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


def forget() -> None:
    with step('storage_failed'):
        (ROOT / STATE).unlink(missing_ok=True)


def save(state: Object) -> None:
    with step('storage_failed'):
        write(state)


def write(state: Object) -> None:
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
    with step('verification_failed'):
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
    # A service before 1.8.0 names the size only in `max_bytes`.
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


def signed_in(state: Object) -> None:
    check('device_code' not in state, 'login_pending')
    if 'access_token' not in state:
        raise ServiceError(401, {'error': 'login_required'})


def call(state: Object, name: str, args: Object) -> Object:
    signed_in(state)
    if name == 'account' and args:
        with step('invalid_arguments'):
            require('refresh_token' not in state and args.keys() == {'decline_renewal'})
            period = args['decline_renewal']
            require(
                re.fullmatch('[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}', period)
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


def concluded(rows: object) -> bool:
    """Two words about each place: nothing else leaves this computer."""
    return isinstance(rows, list) and all(
        isinstance(row, dict)
        and row.keys() == {'finding_id', 'verdict'}
        and all(isinstance(value, str) for value in row.values())
        for row in rows
    )


def snapshot(state: Object, name: str, args: Object) -> str:
    """Check the arguments locally; return the digest of the ZIP to upload."""
    # The only list: conclusions of the agent.
    listed = args.get('verdicts') if name == 'finding_verdicts' else None
    require(
        all(
            isinstance(value, str) or (value is listed and concluded(value))
            for value in args.values()
        )
    )
    if name != 'start_upload':
        return ''
    if state['declarations_enabled'] is True:
        require(args['ownership'] == 'declared-v1')
        digest = args['sha256']
    else:
        require(state['declarations_enabled'] is False)
        require(not {'ownership', 'sha256', 'repo_name'}.intersection(args))
        digest = args.pop('local_sha256')
    require(re.fullmatch('[0-9a-f]{64}', digest) is not None)
    return str(digest)


def invoke(state: Object, name: str, args: Object) -> Object:
    with step('invalid_arguments'):
        digest = snapshot(state, name, args)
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
            forget()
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


def read_zip(path: str, pending: Object) -> bytes:
    with step('file_not_found'), open_file(Path(path)) as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode))
        check(info.st_size <= pending['limit'] <= MAX_ZIP, 'file_too_large')
        body = stream.read(info.st_size + 1)
    check(hashlib.sha256(body).hexdigest() == pending['sha256'], 'file_changed')
    return body


def upload(state: Object, path: str) -> Object:
    signed_in(state)
    check('ticket' in state, 'upload_not_started')
    pending = state['ticket']
    secret = pending['secret']
    require(re.fullmatch('[a-zA-Z0-9_-]{43}', secret) is not None)
    if time.time() >= pending['expires']:
        raise ServiceError(410, {'error': 'upload_expired'})
    body = read_zip(path, pending)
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
    except (OSError, http.client.HTTPException):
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
    # No `match`: older versions must be able to read this file.
    command, *rest = argv or ['']
    if argv == ['login']:
        check(not state, 'session_exists')
        return login()
    if argv == ['account']:
        if 'device_code' in state:
            return exchange(state)
        return call(state, 'account', {})
    if argv == ['close']:
        forget()
        return {'status': 'closed'}
    if command == 'call' and len(rest) == 1:
        # Bytes: the console encoding differs, PowerShell may add a BOM.
        raw = sys.stdin.buffer.read(65537)
        with step('invalid_arguments'):
            require(len(raw) <= 65536)
            args = parse(raw.decode('utf-8-sig'))
        return call(state, rest[0], args)
    if command == 'upload' and len(rest) == 1:
        return upload(state, rest[0])
    raise LocalError('invalid_arguments')


def execute(argv: list[str]) -> str:
    with step('unsafe_folder'):
        require(ROOT.resolve() == ROOT)
        require(private(ROOT.stat(), 0o700))
        # Other users can't read a profile, unlike a folder in the disk root.
        require(not WINDOWS or ROOT.is_relative_to(Path.home().resolve()))
    # One command at a time. The system drops this lock even after a crash.
    with closing(sqlite3.connect(ROOT / LOCK, timeout=0)) as lock:
        lock.execute('BEGIN EXCLUSIVE')
        with step('session_damaged'):
            state = load()
        return safe(run(argv, state), state)


def main(argv: list[str] | None = None) -> int:
    # Never interpolate HTTP errors, local paths, argv or server text.
    argv = sys.argv[1:] if argv is None else argv
    try:
        print(execute(argv))
    except (ServiceError, LocalError) as exc:
        details = exc.details
    except KeyboardInterrupt:
        details = LocalError('interrupted').details
    except sqlite3.Error as exc:
        busy = getattr(exc, 'sqlite_errorcode', None) == sqlite3.SQLITE_BUSY
        details = LocalError('client_busy' if busy else 'storage_failed').details
    except (OSError, http.client.HTTPException):
        details = LocalError('network_error').details
    except (LookupError, OverflowError, RuntimeError, TypeError, ValueError):
        details = LocalError('unexpected_response').details
    else:
        return 0
    if argv == ['call', 'finding_verdicts'] and details['error'] == 'invalid_arguments':
        details['next'] = VERDICTS_STEP
    if argv == ['call', 'upload_status'] and 'reason' not in details:
        details['next'] = STATUS_STEPS.get(details['error'], details['next'])
    print(json.dumps(details), file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
