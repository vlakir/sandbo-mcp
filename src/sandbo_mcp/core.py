"""Only two requests to a fixed Unix socket. No ambient credentials or retries."""

import json
import re
from dataclasses import dataclass
from http import HTTPStatus

import httpx

from sandbo_mcp.registry import TOOLS

SOCKET = '/run/sandbo-mcp/core.sock'
ENDPOINT = 'http://core/internal/mcp/v1'
MAX_REPLY = 4 * 1024 * 1024
GUEST_TOOLS = frozenset(
    {
        'account',
        'start_upload',
        'upload_status',
        'report',
        'findings',
        'compare_reports',
        'finding_verdicts',
    }
)
NAMES = frozenset(str(item['name']) for item in TOOLS)


@dataclass(frozen=True)
class Access:
    mode: str
    tools: frozenset[str]


@dataclass
class RefusalError(Exception):
    status: int


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError
    return result


def parse(body: bytes) -> object:
    data = json.loads(body.decode('utf-8'), object_pairs_hook=_unique)
    # Also reject NaN, overflow to infinity and lone UTF-16 surrogates.
    json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
    return data


async def _read(response: httpx.Response) -> dict[str, object]:
    if (
        response.headers.get('content-type', '').partition(';')[0].strip().lower()
        != 'application/json'
        or 'content-encoding' in response.headers
    ):
        raise ValueError
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > MAX_REPLY:
            raise ValueError
        body.extend(chunk)
    data = parse(bytes(body))
    if not isinstance(data, dict):
        raise TypeError
    if response.status_code == HTTPStatus.OK:
        return data
    if (
        response.status_code in {400, 401, 403, 429, 503}
        and data.keys() == {'error'}
        and isinstance(data['error'], str)
        and re.fullmatch('[a-z_]{1,64}', data['error'])
    ):
        raise RefusalError(response.status_code)
    raise ValueError


class Core:
    def __init__(
        self, transport: httpx.AsyncBaseTransport | None, language: str
    ) -> None:
        self.transport = transport
        self.language = language

    async def _post(self, bearer: str, payload: dict[str, object]) -> dict[str, object]:
        # One request per client: Set-Cookie cannot affect even the subsequent call.
        transport = self.transport or httpx.AsyncHTTPTransport(
            uds=SOCKET,
            trust_env=False,
        )
        async with (
            httpx.AsyncClient(
                transport=transport,
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(60, connect=2, write=5),
            ) as client,
            client.stream(
                'POST',
                ENDPOINT,
                json=payload,
                headers={
                    'Authorization': bearer,
                    'Accept-Encoding': 'identity',
                    'Accept-Language': self.language,
                },
            ) as response,
        ):
            return await _read(response)

    async def access(self, bearer: str) -> Access:
        data = await self._post(bearer, {'operation': 'access'})
        mode = data.get('mode')
        tools = data.get('tools')
        if (
            data.keys() != {'mode', 'tools'}
            or not isinstance(mode, str)
            or mode not in ('account', 'guest')
            or not isinstance(tools, list)
            or not all(isinstance(name, str) and name in NAMES for name in tools)
            or len(set(tools)) != len(tools)
            or (mode == 'guest' and not GUEST_TOOLS.issuperset(tools))
        ):
            raise ValueError
        return Access(mode, frozenset(tools))

    async def call(
        self,
        bearer: str,
        name: str,
        arguments: dict[str, object],
    ) -> dict[str, object]:
        body = await self._post(
            bearer,
            {'operation': 'call', 'name': name, 'arguments': arguments},
        )
        if body.keys() != {'data'} or not isinstance(body['data'], dict):
            raise ValueError
        return body['data']
