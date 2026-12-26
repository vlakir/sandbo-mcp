"""Exercise the isolated chat client offline, including its output boundary."""

import hashlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from unittest.mock import ANY, MagicMock, Mock
from urllib.parse import parse_qs

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('session', ROOT / 'session.py')
assert spec and spec.loader
session = importlib.util.module_from_spec(spec)
spec.loader.exec_module(session)

CLIENT = 'e' * 32
DEVICE = 'sbd_' + 'x' * 43
TOKEN = 'sbm_' + 'y' * 43
REFRESH = 'sbmr_' + 'z' * 43
SECRET = 'A' * 43
URL = 'https://sandbo.ru/mcp/upload/' + SECRET
UPLOAD_ID = 'f' * 32
ZIP = b'PK\x03\x04snap\r\nshot\n\x1a\x00end'
DIGEST = hashlib.sha256(ZIP).hexdigest()
DEVICE_REPLY = {
    'device_code': DEVICE,
    'user_code': 'BCDFGHJK',
    'verification_uri': 'https://sandbo.ru/device',
    'verification_uri_complete': 'https://sandbo.ru/device?user_code=BCDFGHJK',
}
GRANT = {
    'access_token': TOKEN,
    'refresh_token': REFRESH,
    'token_type': 'Bearer',
    'expires_in': 3600,
}
GUEST_GRANT = {**GRANT, 'sandbo_guest': True}


def reply(data: object, status: int = 200) -> tuple[int, bytes]:
    return status, json.dumps(data).encode()


def rpc(**data: object) -> tuple[int, bytes]:
    return reply(
        {
            'jsonrpc': '2.0',
            'id': 'chat',
            'result': {
                'structuredContent': data,
                'isError': 'error' in data,
                'content': [{'type': 'text', 'text': URL}],
            },
        }
    )


@pytest.fixture
def wire(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setattr(session, 'ROOT', tmp_path.resolve())
    monkeypatch.setattr(session.verify, 'verify', Mock())
    transport = Mock(side_effect=AssertionError('unexpected request'))
    monkeypatch.setattr(session, 'request', transport)
    return transport


@pytest.fixture
def cli(wire, monkeypatch, capsys):
    def invoke(*args, stdin=None, failed=False, encoding='utf-8'):
        raw = json.dumps(stdin, ensure_ascii=False).encode(encoding)
        monkeypatch.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(raw), 'ascii'))
        code = session.main(list(args))
        out, err = capsys.readouterr()
        for secret in (CLIENT, DEVICE, TOKEN, REFRESH, SECRET):
            assert secret not in out + err
        if failed:
            assert code == 1 and not out and err == 'Sandbo session failed.\n'
            return None
        assert code == 0 and not err
        return json.loads(out)

    return invoke


def test_device_flow_and_local_close(tmp_path, cli, wire):
    wire.side_effect = [
        reply({'client_id': CLIENT}, 201),
        reply(DEVICE_REPLY),
        reply({'error': 'authorization_pending'}, 400),
        reply({'error': 'slow_down'}, 400),
        reply(GUEST_GRANT),
        rpc(mode='guest', declarations_enabled=False),
        rpc(mode='guest', declarations_enabled=False),
    ]
    assert cli('login') == {
        'verification_uri': 'https://sandbo.ru/device',
        'verification_uri_complete': 'https://sandbo.ru/device?user_code=BCDFGHJK',
        'user_code': 'BCDFGHJK',
    }
    session.verify.verify.assert_called_once_with('https://sandbo.ru/mcp', 'ru')
    path = tmp_path / '.session.json'
    assert session.WINDOWS or stat.S_IMODE(path.stat().st_mode) == 0o600
    assert DEVICE in path.read_text()
    cli('login', failed=True)
    assert wire.call_count == 2
    assert cli('account') == {'status': 'pending'}
    assert wire.call_count == 3
    assert cli('account') == {'status': 'pending'}
    assert wire.call_count == 4
    assert cli('account')['mode'] == 'guest'
    assert TOKEN in path.read_text()
    assert REFRESH in path.read_text() and DEVICE not in path.read_text()
    assert cli('account')['mode'] == 'guest'
    assert [c.args[1] for c in wire.call_args_list] == [
        '/oauth/register',
        '/oauth/device',
        '/oauth/token',
        '/oauth/token',
        '/oauth/token',
        '/mcp',
        '/mcp',
    ]
    assert parse_qs(wire.call_args_list[2].args[3].decode()) == {
        'device_code': [DEVICE],
        'client_id': [CLIENT],
        'resource': ['https://sandbo.ru/mcp'],
        'grant_type': ['urn:ietf:params:oauth:grant-type:device_code'],
    }
    assert wire.call_args.args[2]['Authorization'] == 'Bearer ' + TOKEN
    assert json.loads(wire.call_args.args[3])['params']['name'] == 'account'
    assert cli('close') == cli('close') == {'status': 'closed'}
    assert not path.exists() and wire.call_count == 7


def test_account_does_not_keep_long_lived_credentials(cli, wire):
    session.save({'client_id': CLIENT, 'device_code': DEVICE})
    wire.side_effect = [reply(GRANT), rpc(mode='account', declarations_enabled=True)]
    assert cli('account')['mode'] == 'account'
    assert session.load() == {'access_token': TOKEN, 'declarations_enabled': True}


def test_account_call_declines_only_explicit_period_and_preserves_session(cli, wire):
    state = {'access_token': TOKEN, 'declarations_enabled': True}
    session.save(state)
    period = 'abc12345-6789-4abc-8def-123456789abc'
    prompt = {
        'period_id': period,
        'window': 'expired',
        'period_end': '2026-12-19T17:30:00Z',
    }
    data = {'plan': 'Free', 'declarations_enabled': True}
    wire.side_effect = [rpc(**data, renewal_prompt=prompt), rpc(**data)]
    assert cli('account')['renewal_prompt'] == prompt
    assert session.load() == state
    args = {'decline_renewal': period}
    assert cli('call', 'account', stdin=args) == data
    assert json.loads(wire.call_args.args[3])['params'] == {
        'name': 'account',
        'arguments': args,
    }
    assert session.load() == state
    cli('call', 'account', stdin={'decline_renewal': period.upper()}, failed=True)
    session.save({**state, 'refresh_token': REFRESH})
    cli('call', 'account', stdin=args, failed=True)
    assert wire.call_count == 2


def test_guest_rotates_once_and_keeps_ticket(cli, wire, capsys):
    session.save({'client_id': CLIENT, 'device_code': DEVICE})
    rotated = dict(
        GRANT, access_token='sbm_' + 'b' * 43, refresh_token='sbmr_' + 'c' * 43
    )
    wire.side_effect = [
        reply(GUEST_GRANT),
        rpc(mode='guest', declarations_enabled=True),
        reply({}, 401),
        reply(rotated),
        rpc(mode='guest', declarations_enabled=True),
        reply({'error': 'invalid_grant'}, 400),
    ]
    cli('account')
    session.save({**session.load(), 'ticket': {'secret': SECRET}})
    assert cli('account')['mode'] == 'guest'
    assert parse_qs(wire.call_args_list[3].args[3].decode())['refresh_token'] == [
        REFRESH
    ]
    assert (
        wire.call_args.args[2]['Authorization'] == 'Bearer ' + rotated['access_token']
    )
    state = session.load()
    assert state['ticket']['secret'] == SECRET
    session.save({**state, 'expires_at': 0})
    assert session.main(['account']) == 1
    out, err = capsys.readouterr()
    assert not out and json.loads(err) == {'status': 401, 'error': 'login_required'}
    assert parse_qs(wire.call_args.args[3].decode())['refresh_token'] == [
        rotated['refresh_token']
    ]


@pytest.mark.parametrize('guest', [True, False])
def test_first_account_interrupted_after_device_exchange(cli, wire, guest):
    session.save({'client_id': CLIENT, 'device_code': DEVICE})
    wire.side_effect = [reply(GUEST_GRANT if guest else GRANT), OSError()]
    cli('account', failed=True)
    state = session.load()
    assert 'device_code' not in state
    assert ('refresh_token' in state) is guest
    if guest:
        session.save({**state, 'expires_at': 0})
        wire.side_effect = [reply(GRANT), rpc(mode='guest', declarations_enabled=False)]
        assert cli('account')['mode'] == 'guest'
        assert wire.call_args_list[-2].args[1] == '/oauth/token'
    else:
        assert state == {'access_token': TOKEN}


def test_verification_and_browser_address_fail_closed(cli, wire):
    session.verify.verify.side_effect = ValueError(TOKEN)
    cli('login', failed=True)
    wire.assert_not_called()
    session.verify.verify.side_effect = None
    wire.side_effect = [
        reply({'client_id': CLIENT}, 201),
        reply(dict(DEVICE_REPLY, verification_uri='https://example.org/' + SECRET)),
    ]
    cli('login', failed=True)
    assert not session.load()
    wire.side_effect = [
        reply({'client_id': CLIENT}, 201),
        reply(
            dict(
                DEVICE_REPLY,
                verification_uri_complete='https://sandbo.ru/device?user_code=BCDFGHJL',
            )
        ),
    ]
    cli('login', failed=True)
    assert not session.load()


@pytest.mark.parametrize('declared', [True, False])
def test_upload_exact_snapshot_no_bearer(tmp_path, cli, wire, declared):
    session.save({'access_token': TOKEN, 'declarations_enabled': declared})
    args = {'name': 'sample'}
    fields = {}
    if declared:
        args.update(ownership='declared-v1', sha256=DIGEST)
        fields['declaration'] = {'snapshot': DIGEST}
    else:
        args['local_sha256'] = DIGEST
    wire.side_effect = [
        rpc(upload_id=UPLOAD_ID, upload_url=URL, method='POST', curl=URL, **fields),
        reply({'upload_id': UPLOAD_ID, 'status': 'done', 'extra': SECRET}),
    ]
    result = cli('call', 'start_upload', stdin=args)
    assert result == {'upload_id': UPLOAD_ID, 'method': 'POST', **fields}
    sent = json.loads(wire.call_args.args[3])['params']['arguments']
    assert sent == (args if declared else {'name': 'sample'})
    archive = tmp_path / 'snapshot.zip'
    archive.write_bytes(ZIP + b'changed')
    cli('upload', str(archive), failed=True)
    archive.write_bytes(ZIP)
    link = tmp_path / 'link'
    link.symlink_to(archive)
    cli('upload', str(link), failed=True)
    assert wire.call_count == 1
    assert cli('upload', str(archive))['status'] == 'done'
    assert wire.call_args.args == (
        'POST',
        '/mcp/upload/' + SECRET,
        {'Content-Type': 'application/zip', 'Idempotency-Key': UPLOAD_ID},
        ZIP,
        session.UPLOAD_SECONDS,
    )
    assert SECRET not in (tmp_path / session.STATE).read_text()
    cli('upload', str(archive), failed=True)
    assert wire.call_count == 2


@pytest.mark.parametrize(
    'lost', [TimeoutError(), session.http.client.RemoteDisconnected(), (504, b'<html>')]
)
def test_lost_upload_answer_names_the_next_step(tmp_path, cli, wire, capsys, lost):
    assert session.UPLOAD_SECONDS > 420  # nginx of the service.
    session.save({'access_token': TOKEN, 'declarations_enabled': False})
    wire.side_effect = [
        rpc(upload_id=UPLOAD_ID, upload_url=URL, method='POST', curl=URL),
        lost,
    ]
    cli('call', 'start_upload', stdin={'name': 'sample', 'local_sha256': DIGEST})
    archive = tmp_path / 'snapshot.zip'
    archive.write_bytes(ZIP)
    assert session.main(['upload', str(archive)]) == 1
    error = json.loads(capsys.readouterr().err)
    assert error == {'status': 504, 'error': 'upload_unknown'}


@pytest.mark.parametrize(
    'url',
    [URL + '?secret', URL.replace('sandbo.ru', 'sandbo.ru@evil.org'), URL + '/../'],
)
def test_reject_bad_ticket(cli, wire, url):
    session.save({'access_token': TOKEN, 'declarations_enabled': False})
    wire.side_effect = [rpc(upload_url=url, upload_id=UPLOAD_ID)]
    cli('call', 'start_upload', stdin={'local_sha256': DIGEST}, failed=True)
    assert 'ticket' not in session.load()


def test_reject_redirect_errors_and_reflections(cli, wire):
    session.save({'access_token': TOKEN})
    wire.side_effect = [
        reply({'redirect': URL}, 307),
        ValueError(SECRET),
        rpc(report_id=TOKEN),
        rpc(report_id=URL),
        rpc(error='refused', message=REFRESH),
        rpc(report_id='ok'),
    ]
    for _ in range(5):
        cli('call', 'report', stdin={}, failed=True)
    assert cli('call', 'report', stdin={}) == {'report_id': 'ok'}


@pytest.mark.parametrize(
    'code',
    [
        'quota_exhausted',
        'project_mismatch',
        'upload_invalid',
        'upload_expired',
        'idempotency_conflict',
        'training_limit',
        'too_many_uploads',
    ],
)
def test_actionable_error_without_remote_message(wire, capsys, code):
    session.save({'access_token': TOKEN})
    wire.side_effect = [rpc(error=code, message=URL)]
    assert session.main(['account']) == 1
    out, err = capsys.readouterr()
    assert not out and json.loads(err) == {'status': 200, 'error': code}


@pytest.mark.parametrize('status', [409, 429, 503])
def test_bounded_retry_after_without_response_text(monkeypatch, status):
    connect = MagicMock()
    monkeypatch.setattr(session.http.client, 'HTTPSConnection', connect)
    response = connect.return_value.getresponse.return_value.__enter__.return_value
    response.status = status
    response.length = 0
    response.read.return_value = json.dumps({'error': TOKEN}).encode()
    response.getheader.return_value = '60' if status != 409 else SECRET
    with pytest.raises(session.ServiceError) as caught:
        session.request('POST', '/mcp', {}, b'{}')
    expected = {'status': status, 'error': 'request_failed'}
    if status != 409:
        expected['retry_after'] = 60
    assert caught.value.details == expected


def test_direct_transport_never_follows_redirect(monkeypatch):
    connect = MagicMock()
    monkeypatch.setattr(session.http.client, 'HTTPSConnection', connect)
    connection = connect.return_value
    response = connection.getresponse.return_value.__enter__.return_value
    response.status = 307
    response.length = 0
    response.read.return_value = b''
    assert session.request('POST', '/mcp', {}, b'{}') == (307, b'')
    connect.assert_called_once_with('sandbo.ru', timeout=120, context=ANY)
    connection.request.assert_called_once_with('POST', '/mcp', body=b'{}', headers={})
    connection.close.assert_called_once()


def test_no_declaration_fallback(cli, wire):
    session.save({'access_token': TOKEN, 'declarations_enabled': True})
    cli('call', 'start_upload', stdin={'local_sha256': DIGEST}, failed=True)
    wire.assert_not_called()
    wire.side_effect = [
        rpc(upload_url=URL, upload_id=UPLOAD_ID, declaration={'snapshot': '0' * 64}),
        rpc(
            upload_url=URL,
            upload_id=UPLOAD_ID,
            name=SECRET,
            declaration={'snapshot': DIGEST},
        ),
    ]
    for _ in range(2):
        cli(
            'call',
            'start_upload',
            stdin={'ownership': 'declared-v1', 'sha256': DIGEST},
            failed=True,
        )
        assert 'ticket' not in session.load()


@pytest.mark.skipif(os.name == 'nt', reason='POSIX owner and mode')
def test_private_files_only(tmp_path, cli, wire):
    state = tmp_path / session.STATE
    target = tmp_path / 'other'
    target.write_text(json.dumps({'access_token': TOKEN}))
    target.chmod(0o600)
    state.symlink_to(target)
    cli('close', failed=True)
    assert state.is_symlink()
    state.unlink()
    os.link(target, state)
    cli('account', failed=True)
    target.unlink()
    state.chmod(0o644)
    cli('account', failed=True)
    state.chmod(0o600)
    tmp_path.chmod(0o755)
    cli('account', failed=True)
    wire.assert_not_called()


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-8-sig'])
def test_arguments_do_not_depend_on_console_encoding(cli, wire, encoding):
    session.save({'access_token': TOKEN})
    wire.side_effect = [rpc(name='Салон')]
    args = {'name': 'Салон'}
    assert cli('call', 'report', stdin=args, encoding=encoding) == args
    assert json.loads(wire.call_args.args[3])['params']['arguments'] == args


def test_one_command_at_a_time(tmp_path, cli, wire):
    session.save({'access_token': TOKEN})
    with closing(sqlite3.connect(tmp_path / session.LOCK)) as other:
        other.execute('BEGIN EXCLUSIVE')
        cli('account', failed=True)
        cli('close', failed=True)
        wire.assert_not_called()
    assert cli('close') == {'status': 'closed'}


def test_windows_needs_a_folder_inside_the_profile(
    tmp_path, cli, wire, monkeypatch, capsys
):
    # Windows has no owner or mode; the location stands in for them.
    monkeypatch.setattr(session, 'WINDOWS', True)
    for name in ('getuid', 'O_NOFOLLOW', 'O_NONBLOCK'):
        monkeypatch.delattr(os, name, raising=False)
    tmp_path.chmod(0o755)
    monkeypatch.setattr(Path, 'home', lambda: tmp_path / 'other')
    assert session.main(['close']) == 1
    assert capsys.readouterr() == ('', 'Move the client into your user profile.\n')
    monkeypatch.setattr(Path, 'home', lambda: tmp_path.parent)
    session.save({'access_token': TOKEN})
    wire.side_effect = [rpc(report_id='ok')]
    assert cli('call', 'report', stdin={}) == {'report_id': 'ok'}
    assert cli('close') == {'status': 'closed'}


@pytest.mark.parametrize(('windows', 'busy', 'ok'), [(1, 3, 1), (1, 99, 0), (0, 1, 0)])
def test_busy_state_file_is_retried_only_on_windows(monkeypatch, windows, busy, ok):
    monkeypatch.setattr(session, 'WINDOWS', bool(windows))
    monkeypatch.setattr(session.time, 'sleep', Mock())
    source = Mock()
    source.replace.side_effect = [PermissionError()] * busy + [None]
    if ok:
        session.replace(source, Mock())
        assert source.replace.call_count == busy + 1
    else:
        with pytest.raises(PermissionError):
            session.replace(source, Mock())
        assert source.replace.call_count == (21 if windows else 1)


def test_isolated_entry_point(tmp_path):
    tmp_path.chmod(0o700)
    for name in ('verify.py', 'session.py', 'sandbo.pub'):
        shutil.copy(ROOT / name, tmp_path)
    result = subprocess.run(
        [sys.executable, '-I', 'session.py', 'close'],
        cwd=tmp_path,
        capture_output=True,
        timeout=10,
        check=True,
    )
    assert json.loads(result.stdout) == {'status': 'closed'}
    assert not result.stderr and not (tmp_path / '__pycache__').exists()
