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

For a project declaration, your agent asks about ownership separately from
permission to send code. For Git it also shows the full URL and asks whether
the repository name contains none of your personal data. Sandbo retains
the declarations and outcome indefinitely for disputes, even after account
deletion. The record includes the Git URL and commit or a keyed fingerprint
of the ZIP. A URL can still identify a person. This applies to guests and
all plans. The agent must not attach the conversation.

`start_upload` asks for a single-use address. It **doesn't send the ZIP**.
If you approve the upload, the client sends the archive directly to Sandbo's
upload service. Ask to see the file list first. The agent takes the whole
project by the list of Git: nested repositories, dot files and new files too,
without the history and ignored files. It names every key, `.env`, dump and export
of data about people (customers, users, employees, patients, students and others)
and leaves them out unless you ask. Names and emails
of authors in manifests, licences and docs are ordinary code and are sent.
A key in Git is a problem in itself: replace it. Before the upload it tells you the number of files,
the size and what is left out of the ZIP it has built, and waits for your yes. Checking a project doesn't grant permission to edit it.

Sandbo doesn't keep the code. It reads the archive in memory and erases it
right after the check, or when the service restarts after a failure. The
report has file paths, line numbers and package names, but no source
fragments or secret values. A guest report is available for up to 24 hours,
an account report for up to a year. See [how we handle code](https://sandbo.ru/trust).

The scanner, storage and account system aren't in this repository. Reading
this code can't tell you what runs on the hosted service or whether your
agent will follow the instructions.

## Check the hosted service before connecting

Use a copy of this release you trust independently of the server, outside
the project you're checking. With Python 3.11+ on Linux, macOS or Windows, compare the
actual client URL to `https://sandbo.ru/mcp` and run:

```sh
python3 -I verify.py https://sandbo.ru/mcp --language en
```

On Windows use `python` or `py -3` instead of `python3`.

The [verifier](verify.py) uses the [release key](sandbo.pub), not a key
from the remote server. It checks the signed passport, the selected guide
and the discovery replies without signing in or reading your project.
Stop on any mismatch. Passing this check doesn't verify later replies,
the scanner or the code running on the host. It doesn't change your client.

## Use MCP without changing your project's settings

If the current chat cannot attach a temporary MCP server, use the
[standalone client](session.py) in a fresh private directory (mode `0700`,
on Windows a folder inside your user profile) outside the project. Use the same trusted release and prerequisites as above.
Run `python3 -I session.py login`, open `verification_uri_complete` on
sandbo.ru and check the code against `user_code`. If the link doesn't work,
enter the code at `verification_uri`. Approve access to your account or
continue as a guest. Then run `python3 -I session.py account` in the same
directory. Check the mode and remaining allowance before continuing.
For guests only, the client keeps a rotating refresh token in the private
session file. Renewing access does not extend the original 24 hours.
Do not share the directory, put it in a ZIP, or paste tokens into the chat.
Run `python3 -I session.py close` and remove the temporary directory when
done. Local cleanup does not revoke the grant on the server.

If `account` returns `renewal_prompt`, ask once about paid Junior renewal,
even if checks remain. Don't ask a second question about the limit. Only
on explicit refusal run `python3 -I session.py call account` with
`{"decline_renewal":"<period_id>"}` on stdin, using the ID from that prompt.
This stops reminders for that period across chats. Only on yes, open
https://sandbo.ru/cabinet/billing. The owner pays. Check `account` again
after payment. An active Junior plan doesn't prove prepayment; never place
a second order. Keep the project and connection.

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
   `initialize`. Without a token `initialize` answers 401, so that a client
   starts the login; only `verify.py` reads the greeting. Only permitted calls go to the backend over a Unix socket.
3. [results.py](src/sandbo_mcp/results.py) checks reply fields and upload
   URLs. Pass `upload_url` to an HTTP client in memory or to `curl` on
   standard input, never in its arguments. The old
   `curl` and `upload_command` fields contain guidance, not commands.
4. [Tests](tests/test_server.py) show what happens with a bad token, a
   tampered URL or an unexpected field. To build the package, run `uv build`.
