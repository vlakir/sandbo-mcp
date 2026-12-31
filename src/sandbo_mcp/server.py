"""Stateless Streamable HTTP (MCP 2025-06-18), one event loop per worker."""

import asyncio
import json
import os
import re
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, cast

import httpx
from jsonschema import Draft202012Validator
from starlette.applications import Starlette
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from sandbo_mcp import prompts
from sandbo_mcp.core import Access, Core, RefusalError, parse
from sandbo_mcp.exits import offer
from sandbo_mcp.registry import TOOLS
from sandbo_mcp.results import render

if TYPE_CHECKING:
    from starlette.requests import Request

MAX_BODY = 64 * 1024
MAX_ACTIVE = 8
MAX_WAIT = 5  # seconds for a slot; a call usually takes less than one
MAX_SECONDS = 65
MAX_ARGUMENT = 2048
HEADERS = {
    'Cache-Control': 'no-store',
    'Referrer-Policy': 'same-origin',
    'Content-Security-Policy': (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    ),
    'X-Content-Type-Options': 'nosniff',
}
CHALLENGE = (
    'Bearer resource_metadata="https://sandbo.ru/.well-known/oauth-protected-resource"'
)
VERIFIER = 'sandbo-verifier'  # clientInfo.name of every released verify.py
AUTH = re.compile(r'(?i:Bearer) (sbm_[A-Za-z0-9_-]{43})')
VALIDATORS = {
    str(tool['name']): Draft202012Validator(cast('dict[str, Any]', tool['schema']))
    for tool in TOOLS
}
_LANGUAGE = re.compile(
    r'(en|ru|\*)(?:-[a-z0-9]{1,8})*'
    r'(?:\s*;\s*q\s*=\s*(0(?:\.\d{0,3})?|1(?:\.0{0,3})?|\.\d{1,3}))?'
)


def choose_language(header: str) -> str:
    """Prefer the highest accepted weight, then the first matching language."""
    choices: dict[str, tuple[float, int]] = {}
    for position, clause in enumerate(header.lower().split(',')):
        match = _LANGUAGE.fullmatch(clause.strip())
        if match:
            code, weight = match.groups()
            rank = (float(weight or 1), -position)
            choices[code] = max(choices.get(code, rank), rank)
    wildcard = choices.get('*', (0.0, 0))
    ru = choices.get('ru', wildcard)
    return 'ru' if ru[0] > 0 and ru > choices.get('en', wildcard) else 'en'


def _public() -> dict[str, dict[str, object]]:
    return {
        'initialize': {
            'protocolVersion': '2025-06-18',
            'capabilities': {
                'tools': {'listChanged': False},
                'prompts': {'listChanged': False},
                'resources': {'subscribe': False, 'listChanged': False},
            },
            'serverInfo': {'name': 'sandbo', 'version': '1.8.4'},
            'instructions': prompts.instructions(),
        },
        'ping': {},
        'tools/list': {'tools': prompts.tools()},
        'prompts/list': {'prompts': prompts.prompts()},
        'resources/list': {'resources': prompts.resources()},
    }


RUSSIAN_ERRORS = {
    'Parse error': 'Не удалось прочитать JSON',
    'Batch requests are not supported': 'Пакетные запросы не поддерживаются',
    'Invalid Request': 'Некорректный запрос',
    'Invalid params': 'Некорректные параметры',
    'Invalid arguments': 'Некорректные аргументы',
    'Unknown resource': 'Ресурс не найден',
    'Unknown prompt': 'Подсказка не найдена',
    'Unknown tool': 'Инструмент не найден',
    'Method not found': 'Метод не найден',
}


class _StopError(Exception):
    def __init__(self, response: Response) -> None:
        super().__init__(response.status_code)
        self.response = response


def _stop(response: Response) -> NoReturn:
    raise _StopError(response)


def _refusal(status: int) -> JSONResponse:
    headers = HEADERS.copy()
    body = {'error': 'bad_request'}
    if status == HTTPStatus.UNSUPPORTED_MEDIA_TYPE:
        body = {'error': 'unsupported_media_type'}
    elif status == HTTPStatus.CONTENT_TOO_LARGE:
        body = {'error': 'payload_too_large'}
    elif status == HTTPStatus.UNAUTHORIZED:
        body = {'error': 'auth_required', 'docs': prompts.docs()}
        headers['WWW-Authenticate'] = CHALLENGE
    elif status == HTTPStatus.FORBIDDEN:
        body = {
            'error': 'insufficient_scope',
            'message': prompts.text(
                'This token lacks a required scope (reports:read or checks:run).',
                'У токена нет нужного права (reports:read или checks:run).',
            ),
            'docs': prompts.docs(),
        }
    elif status in (HTTPStatus.TOO_MANY_REQUESTS, HTTPStatus.SERVICE_UNAVAILABLE):
        headers['Retry-After'] = '5'
        body = {
            'error': 'rate_limited'
            if status == HTTPStatus.TOO_MANY_REQUESTS
            else 'service_unavailable'
        }
    body['hint'] = offer(body['error'])
    return JSONResponse(body, status_code=status, headers=headers)


def _result(ident: object, result: dict[str, object]) -> JSONResponse:
    return JSONResponse(
        {'jsonrpc': '2.0', 'id': ident, 'result': result},
        headers=HEADERS,
    )


def _error(
    ident: object, code: int, message: str, status: int = 200, *, tool: str = ''
) -> JSONResponse:
    # Clients show the model only `message` of a protocol error.
    hint = offer('invalid_arguments' if code == -32602 else 'bad_request', tool)
    message = prompts.text(message, RUSSIAN_ERRORS[message]) + '. ' + hint
    return JSONResponse(
        {'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': message}},
        status_code=status,
        headers=HEADERS,
    )


def _tool_result(payload: dict[str, object]) -> dict[str, object]:
    if 'hint' in payload:  # Read first, and never cut off with a long answer.
        payload = {'hint': payload['hint'], **payload}
    prompt = payload.get('prompt')
    if isinstance(prompt, str) and prompt:
        text = prompt
    else:
        text = json.dumps(payload, ensure_ascii=False)
    return {
        'content': [{'type': 'text', 'text': text}],
        'structuredContent': payload,
        'isError': 'error' in payload,
    }


async def _read_request(request: Request) -> bytes:
    types = request.headers.getlist('content-type')
    if (
        len(types) != 1
        or types[0].partition(';')[0].strip().lower() != 'application/json'
    ):
        raise RefusalError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
    sizes = request.headers.getlist('content-length')
    if len(sizes) > 1 or (sizes and not re.fullmatch('[0-9]{1,20}', sizes[0])):
        raise RefusalError(HTTPStatus.BAD_REQUEST)
    if len(sizes) == 1 and int(sizes[0]) > MAX_BODY:
        raise RefusalError(HTTPStatus.CONTENT_TOO_LARGE)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            raise RefusalError(HTTPStatus.CONTENT_TOO_LARGE)
        body.extend(chunk)
    return bytes(body)


def _read_json(body: bytes) -> dict[str, object]:
    try:
        data = parse(body)
    except ValueError, RecursionError:
        _stop(_error(None, -32700, 'Parse error', status=400))
    if isinstance(data, list):
        _stop(_error(None, -32600, 'Batch requests are not supported', status=400))
    if not isinstance(data, dict) or data.get('jsonrpc') != '2.0':
        _stop(_error(None, -32600, 'Invalid Request', status=400))
    if not isinstance(data.get('method'), str):
        _stop(_error(None, -32600, 'Invalid Request', status=400))
    if 'id' in data and type(data['id']) not in (str, int):
        _stop(_error(None, -32600, 'Invalid Request', status=400))
    return data


def _resources() -> dict[str, dict[str, str]]:
    public = Path(os.environ.get('SANDBO_MCP_PUBLIC_DIR', '/usr/share/sandbo-mcp'))
    resources = {}
    for uri, path, mime in (
        (prompts.DOCS_URI, prompts.GUIDES[prompts.language.get()], 'text/markdown'),
        (prompts.TRAINING_URI, 'training/info.json', 'application/json'),
    ):
        try:
            text = (public / path).read_text(encoding='utf-8')
            if not text.strip():
                continue
            if uri == prompts.TRAINING_URI:
                text = prompts.training_info(text)
        except OSError, ValueError, TypeError, RecursionError:
            continue
        resources[uri] = {'uri': uri, 'mimeType': mime, 'text': text}
    return resources


def _prompt(ident: object, params: dict[str, object], access: Access) -> Response:
    name = params.get('name')
    args = params.get('arguments', {})
    description = next(
        (p['description'] for p in prompts.prompts() if p['name'] == name), None
    )
    if not isinstance(name, str) or not description:
        return _error(ident, -32602, 'Unknown prompt')
    if name == 'training' and access.mode == 'guest':
        return _refusal(HTTPStatus.FORBIDDEN)
    if (
        not isinstance(args, dict)
        or args.keys() - {'name'}
        or not isinstance(args.get('name', ''), str)
        or (args and name == 'training')
    ):
        return _error(ident, -32602, 'Invalid arguments')
    text = prompts.prompt_text(name, args)
    return _result(
        ident,
        {
            'description': description,
            'messages': [{'role': 'user', 'content': {'type': 'text', 'text': text}}],
        },
    )


def _verifier(params: object) -> bool:
    """
    `verify.py` reads the public greeting before anyone signs in.

    Others get 401 on `initialize`: after 200 Claude Code and Cursor take the
    server for connected and never offer the login. The greeting is public, so
    a borrowed name gives nothing.
    """
    client = params.get('clientInfo') if isinstance(params, dict) else None
    return isinstance(client, dict) and client.get('name') == VERIFIER


def _bearer(request: Request) -> str:
    values = request.headers.getlist('authorization')
    if not values:
        return ''
    match = AUTH.fullmatch(values[0]) if len(values) == 1 else None
    if match is None:
        raise RefusalError(HTTPStatus.UNAUTHORIZED)
    return 'Bearer ' + match[1]


def _resource(
    ident: object,
    params: object,
    access: Access | None,
    resources: dict[str, dict[str, str]],
) -> Response:
    if not isinstance(params, dict):
        return _error(ident, -32602, 'Invalid params')
    uri = params.get('uri')
    if isinstance(uri, str) and uri in (prompts.DOCS_URI, prompts.TRAINING_URI):
        if uri not in resources:
            return _refusal(HTTPStatus.SERVICE_UNAVAILABLE)
        return _result(ident, {'contents': [resources[uri]]})
    if access is None:
        return _refusal(HTTPStatus.UNAUTHORIZED)
    return _error(ident, -32602, 'Unknown resource')


async def _private(
    ident: object,
    method: str,
    params: object,
    *,
    bearer: str,
    access: Access,
    core: Core,
) -> Response:
    if not isinstance(params, dict) or params.keys() - {'name', 'arguments', '_meta'}:
        return _error(ident, -32602, 'Invalid params')
    if method == 'prompts/get':
        return _prompt(ident, params, access)
    name = params.get('name')
    args = params.get('arguments', {})
    if not isinstance(name, str) or name not in VALIDATORS:
        return _error(ident, -32602, 'Unknown tool')
    if name not in access.tools:
        return _refusal(HTTPStatus.FORBIDDEN)
    if isinstance(args, dict) and isinstance(rows := args.get('verdicts'), str):
        # The temporary client before 1.8.4 sends only strings, some models too.
        try:
            args = {**args, 'verdicts': json.loads(rows)}
        except ValueError, RecursionError:
            return _error(ident, -32602, 'Invalid arguments', tool=name)
    if (
        not isinstance(args, dict)
        or not VALIDATORS[name].is_valid(args)
        or (access.mode == 'guest' and 'decline_renewal' in args)
        or any(
            not v.isprintable() or len(v) > MAX_ARGUMENT
            for v in args.values()
            if isinstance(v, str)
        )
    ):
        return _error(ident, -32602, 'Invalid arguments', tool=name)
    data = await core.call(bearer, name, args)
    return _result(ident, _tool_result(render(access, name, args, data)))


def create_app(*, transport: httpx.AsyncBaseTransport | None = None) -> Starlette:
    """Inject an in-memory core transport in tests only."""
    resources = {}
    public = {}
    for language in prompts.GUIDES:
        with prompts.language.set(language):
            resources[language] = _resources()
            public[language] = _public()
    slots = asyncio.Semaphore(MAX_ACTIVE)

    async def dispatch(request: Request) -> Response:
        lang = prompts.language.get()
        core = Core(transport, lang)
        body = await _read_request(request)
        bearer = _bearer(request)
        access = await core.access(bearer) if bearer else None
        rpc = _read_json(body)
        if 'id' not in rpc:
            return Response(status_code=HTTPStatus.ACCEPTED, headers=HEADERS)
        ident = rpc['id']
        method = str(rpc['method'])
        params = rpc.get('params', {})
        if method == 'initialize' and access is None and not _verifier(params):
            return _refusal(HTTPStatus.UNAUTHORIZED)
        if method in public[lang]:
            return _result(ident, public[lang][method])
        if method == 'resources/read':
            return _resource(ident, params, access, resources[lang])
        if method not in ('prompts/get', 'tools/call'):
            return _error(ident, -32601, 'Method not found')
        if access is None:
            return _refusal(HTTPStatus.UNAUTHORIZED)
        return await _private(
            ident, method, params, bearer=bearer, access=access, core=core
        )

    async def handle(request: Request) -> Response:
        # A burst waits its turn before the body is read. The server bounds
        # the number of connections, so the queue can't grow.
        try:
            async with asyncio.timeout(MAX_SECONDS):
                async with asyncio.timeout(MAX_WAIT):
                    await slots.acquire()
                try:
                    return await dispatch(request)
                finally:
                    slots.release()
        except _StopError as error:
            return error.response
        except RefusalError as error:
            return _refusal(error.status)
        except httpx.HTTPError, TimeoutError, ValueError, TypeError, RecursionError:
            return _refusal(HTTPStatus.SERVICE_UNAVAILABLE)
        except ClientDisconnect:  # left the queue; nobody reads this answer
            return _refusal(HTTPStatus.SERVICE_UNAVAILABLE)

    async def mcp(request: Request) -> Response:
        lang = choose_language(','.join(request.headers.getlist('accept-language')))
        with prompts.language.set(lang):
            response = await handle(request)
        response.headers['Content-Language'] = lang
        response.headers['Vary'] = 'Accept-Language'
        return response

    app = Starlette(routes=[Route('/mcp', mcp, methods=['POST'])])
    app.router.redirect_slashes = False
    return app
