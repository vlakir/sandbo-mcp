# sandbo-mcp

[По-русски](README.ru.md) · [Apache 2.0](LICENSE)

This is the part of Sandbo that talks to your coding agent. Start with
[the tool list](src/sandbo_mcp/registry.py) and
[the instructions your agent receives](src/sandbo_mcp/prompts.py).
You can read both without signing in, installing anything or sharing a project.

## What leaves my machine?

The server sees what the client sends: the MCP request, its arguments and,
for private calls, a bearer token. It sees the reply too, including findings
and file names. It can't browse your disk or read the rest of your chat.
Your agent may have broader access.

`start_upload` asks for a single-use address. It **doesn't send the ZIP**.
If you approve the upload, the client sends the archive directly to Sandbo's
upload service. Ask to see the file list first. Leave out keys, `.env`, Git
history, dumps and real user data. Checking a project doesn't grant permission
to edit it.

The scanner, storage and account system aren't in this repository. Reading
this code can't tell you what runs on the hosted service or whether your
agent will follow the instructions.

## Check the hosted service before connecting

Use a copy of this release you trust independently of the server, outside
the project you're checking. With Python 3.11+ and OpenSSL 3, compare the
actual client URL to `https://sandbo.ru/mcp` and run:

```sh
python3 -I verify.py https://sandbo.ru/mcp --language en
```

The [verifier](verify.py) uses the [release key](sandbo.pub), not a key
from the remote server. It checks the signed passport, the selected guide
and the discovery replies without signing in or reading your project.
Stop on any mismatch. Passing this check doesn't verify later replies,
the scanner or the code running on the host. It doesn't change your client.

## Try discovery on your own machine

With Python 3.14 and [uv](https://docs.astral.sh/uv/), run these commands
from this directory. The first run downloads dependencies. Tests use a fake
backend and need no Sandbo account.

```sh
uv run --locked pytest
SANDBO_MCP_PUBLIC_DIR="$PWD" uv run --locked uvicorn sandbo_mcp.server:create_app \
  --factory --workers 1 --host localhost --port 8765 --no-access-log --no-proxy-headers
```

In a second terminal, ask the local server what it can do:

```sh
curl -q --noproxy '*' -sS http://localhost:8765/mcp \
  -H 'Content-Type: application/json' -H 'Accept-Language: en' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

Look for `result.tools` and the `inputSchema` of `start_upload`. Change
`en` to `ru` or `ru, en;q=0.5` to see the same tools in Russian. English is
the default. Both versions ask the agent to reply in your conversation's
language. Stop the server with Ctrl+C.

Discovery works on its own. Reading the guides requires `docs/agent.en.md`
and `docs/agent.md`; the sample uses `training/info.json`. A missing resource
returns 503. Private calls need the Sandbo backend, even on a local server.
Don't paste a live token into this example.

## Follow a request

1. [server.py](src/sandbo_mcp/server.py) handles `POST /mcp`, checks input
   and limits load. No sessions, batch requests or event streams.
2. [core.py](src/sandbo_mcp/core.py) checks any supplied token, even on
   `initialize`. Only permitted calls go to the backend over a Unix socket.
3. [results.py](src/sandbo_mcp/results.py) checks reply fields and upload
   URLs. Pass `upload_url` directly to your HTTP client in memory. The old
   `curl` and `upload_command` fields contain guidance, not commands.
4. [Tests](tests/test_server.py) show what happens with a bad token, a
   tampered URL or an unexpected field. To build the package, run `uv build`.
