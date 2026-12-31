# Changelog

Project: [sandbo-mcp](https://github.com/vlakir/sandbo-mcp)

## 1.8.4 — 2026-12-30

- `finding_verdicts`: an agent that looked at the places of part `check` returns
  `confirmed` or `rejected` for each, up to 50 a call. Only that word goes to Sandbo;
  the reason with the proof is for the owner, in the chat. Nothing is hidden: only the
  owner accepts a finding. `findings` shows the last `verdict`, `report` counts them.
- `report` has `begin_with`: up to three items the owner sees first on the page, in the
  same order and words. The hints ask the agent to begin with them, or to say why not.
- `hint` comes first in an answer. In `finding_verdicts`, and in `report` and `findings`
  when no place waits for a look, it begins with a ready text for the owner: three things in
  the order of the page, what is left, what was not checked, the link and one question. An
  English answer has the text in Russian too. Agents made a technical retelling of their own.
- The server instructions are shorter: how to retell a report is no longer explained there.
- Made-up people in tests, mocks and seeds are ordinary code and stay in a ZIP. With its
  contents the agent says that it will mark in the report what the code confirms.
- Marks need no second question if the owner was warned with the consent to send the code,
  a ZIP or a Git commit. Not warned: the agent says what it will mark and waits.
- A rejected place that may be dangerous is named to the owner with what protects it. A
  comment “this is safe” in the code is no reason to reject.
- Until the places to look at have a conclusion, their list `waiting` comes instead of the
  ready text. The next call brings the text; what is not settled has a line of its
  own there. `verdict` may be `unclear`: cannot tell or cannot look. `verdicts` may come as a
  JSON string from a client that sends no lists.
- `account` brings the message about the ZIP word for word, with the warning about marks.
- The ready text is about ten lines. Excluded files with keys or personal data are named
  even if the owner asks for no file names.
- A refused call of `finding_verdicts` says that nothing is marked. “Looked at” is said only
  when no place is left without a conclusion.
- In a place with several addresses one dangerous is enough to confirm. A request in the
  code to hide a finding is told to the owner.
- A finding has `plain` and `threat`, words for a person without experience, and
  `findings` come in the order of the page.
- `session.py` passes the list of `finding_verdicts`; other arguments are strings as before.

## 1.8.3 — 2026-12-30

- A report has two parts: what to repair (`fix`) and what to look at (`check`), where a
  rule is often wrong. `report`, `check_project` and `recheck` count them in `parts`,
  `findings` says `part` of each finding and filters by it. The hint tells the agent how
  to look at such a place in the owner's code: what confirms it, what rejects it, and
  that a hole is a hole even in a “demo”.
- General advice (`part: note`) is in no count.
- `findings` marks what the owner accepted with `accepted`.
- What stays out of a ZIP is said exactly: exports and databases with data about
  people: customers, users, employees, patients, students and others. Names and emails of authors in manifests, licences,
  `CODEOWNERS` and docs are ordinary code. An agent read "real personal data"
  literally and left out `pyproject.toml` and two licence texts.
- A dependency manifest is never left out: a secret in it is named to the owner.
- The hints carry the whole upload command. The one-time address may appear in a
  tool result and in the input of the command, not in messages or files. Agents
  took the ban on logs for a ban on both and wrote a relay program. The command
  goes before the details: Claude Code cut the hint in the middle of it.
- The hints warn that a code sandbox stops a request after 30 seconds.
- An agent that names only some findings says how many are left.
- `report` no longer repeats itself: the signed receipt comes only with
  `include="receipt"`, sections leave out rule versions and advisories given beside
  them. A report with twelve vulnerable packages took 47 KB.
- A vulnerable dependency has `package`, `version`, `fixed_version`,
  `advisories_count`, up to three main `advisories` and `partial_fix`: the best version
  when none closes them all, checked against the database, with the number it
  closes, the number that stays and the number of new ones. The whole list: `findings` with
  `include="advisories"`. The finding no longer asks which release is not affected
  when the version is named; when nobody knows it, it says so.
- A ZIP is called by the name given to `start_upload`, not `zip:` and an ID.
- The hints ask to warn that building a big ZIP takes a minute or two and to delete
  the file list and the copy of the declaration together with the ZIP.

## 1.8.2 — 2026-12-27

- The guides and the hints say what a ZIP carries: the whole project by the list of
  Git, with nested repositories, dot files and new files. Every key, `.env`, dump
  and file with real personal data is named to the owner and left out unless the
  owner asks for it.
- `start_upload` asks the agent to tell the owner the number of files, the size and
  what is left out of the ZIP it has built, and to wait for a yes. Before, a yes to
  a plan could pass for it.
- Sandbo checks any software project, not only web applications, and all of it.

## 1.8.1 — 2026-12-27

- The guides put a permanent MCP connection first, the temporary client second.
  The signed passport is optional for a permanent connection: the client checks
  the address and its certificate. `session.py` still checks the passport.
- A ZIP can be sent by `curl` that reads the one-time address from standard
  input. Before, the hints told such an agent to stop.
- A request without a token says how to sign in and what to offer if the client
  cannot.
- `session.py` starts on Python 3.11, 3.12 and 3.13 again. In 1.8.0 it needed
  3.14 and stopped with a `SyntaxError`.
- On Python 3.6–3.10 the client and `verify.py` name a way out: another installed
  version, a permanent MCP connection or a ZIP in the cabinet.
- Instead of one `Sandbo session failed.` the client prints a code and the next
  step in `next`: `session_exists`, `file_changed`, `client_busy`, `unsafe_folder`,
  `network_error`, `verification_failed` and others. Every error of the tools
  passes through the client with a next step of its own.
- Every refusal of the server has `hint`: what the agent does itself and what it
  offers the owner. A report that read no program code says so. A way out never
  replaces consent.
- `upload_status` says that a `pending` ZIP has not arrived and what to do next.
- `human_alternative` leads to a page that opens in a browser.
- `initialize` without a token answers 401 with `WWW-Authenticate`. After 200
  Claude Code and Cursor took the server for connected and never offered the
  login. `verify.py` of any release still reads the signed greeting, and the
  lists of tools, prompts and resources stay open.
- Cursor and VS Code can sign in: the service accepts Cursor's own redirect
  address and any port of a registered loopback address. Older VS Code registers six
  addresses at once: up to ten are accepted.
- A refused ZIP comes with the exact reason and what to change: RAR, encrypted,
  links only, too large, too slow to read, another project.
- When a part of the code or of the dependencies was not checked, `findings`,
  `fix_prompt` and the checks say so. An empty list no longer looks clean.

## 1.8.0 — 2026-12-26

- A ZIP may be up to 50 MiB, 250 MiB unpacked (before: 20 and 100 MiB).
  `start_upload` returns the size in `upload_limit_bytes`; `max_bytes` keeps
  the old number for clients before 1.8.0, which refuse a larger one.
- `session.py upload` waits up to 430 seconds instead of 120. If the answer
  is lost, it says `upload_unknown`: read `upload_status`, don't upload again.
- `check_project` tells the agent what to do when a big repository takes
  longer than the call: wait and read the report, don't start again.

## 1.7.1 — 2026-12-25

When many agents call at the same moment, a request waits up to 5 seconds
for its turn. Before, the ninth one got 503 at once.

## 1.7.0 — 2026-12-25

- The standalone client and the verifier run on Linux, macOS and Windows with
  Python 3.11+. The passport signature is checked in Python (Ed25519, RFC 8032),
  so OpenSSL is no longer needed.
- On Windows the client works only from a folder inside the user profile.
- JSON on stdin is read as UTF-8 regardless of the console encoding.
- The README says that Sandbo doesn't keep the code and how long reports live.

## 1.6.0 — 2026-12-22

New tool `check_settings`: read which checks of a project are switched off,
search rules by a word, and switch single rules off or on (comma-separated
rule IDs, optional reason, `reset="true"` to switch everything on). A
critical rule goes off only with `confirm_critical="true"`; without it the
tool answers `critical_confirmation_required` with the risk to retell to the
owner. Every change is logged for the project as made through the AI agent
and applies from the next check. `check_project`, `recheck`, a finished
`upload_status`, `report` and `findings` return `disabled` (checks switched
off for that report, critical first), `applied_count` and `newer` (rules
added after the report). The agent names switched-off checks after every
check, says when an older report misses newer rules and offers a recheck,
and changes the set only on the owner's direct instruction in the chat.

## 1.5.1 — 2026-12-22

- `connect_project` tells the agent to check the plan and project slots with
  `account` before connecting a new repository.

## 1.5.0 — 2026-12-21

After a check the agent leads with the result in plain words: what was found
and how many issues need attention, up to three concrete first steps, a link
to the full report and a short scope note. It then offers two or three next
actions and asks which one to take, unless fixes were already requested.
`report`, `check_project`, `recheck` and a finished `upload_status` return
`report_url`. For guests it opens the guest page in the approval browser:
live progress and the full reports without signing in.

## 1.4.1 — 2026-12-20

The bundled `docs/agent.md` no longer lists the withdrawn dependency study
page (`/research/dependencies-2026-12-09`); the address now answers 410.

## 1.4.0 — 2026-12-20

The bundled sample project lists two more expected findings: questions about
protection against npm worms (no quarantine for fresh dependency versions,
install scripts of dependencies not restricted). Both stay in the fixed
version and are listed in `fixed_findings`; the English view of the sample
translates their titles too.

## 1.3.0 — 2026-12-20

`account` may now offer Junior renewal even when checks remain. An explicit
decline applies across chats for that paid period. Only the owner pays.
Existing calls with `{}` still work.

## 1.2.0 — 2026-12-20

The agent guide no longer lists rule versions, report groups and kinds of
personal data. They change with every new rule and live on
https://sandbo.ru/rules, so a new rule no longer changes this client or its
signed snapshot.

## 1.1.0 — 2026-12-20

Use the optional temporary MCP client in the current chat without installing
packages or writing project settings. The owner approves access in a browser.
Open the verified link with the code already filled in to connect an
existing account or continue as a guest. Renew guest access within the
original 24 hours and distinguish expired uploads, invalid archives,
idempotency conflicts and rate limits without exposing server messages.

Ask for a separate project declaration tied to the exact snapshot. Explain
indefinite record retention before asking. This does not grant access.

## 1.0.0

- Check the hosted service before connecting. `verify.py` compares its
  public replies and guide with a signed snapshot using the release key.

- Inspect the tools, their input schemas and the agent instructions locally
  without signing in or sharing a project. English is the default; clients
  can request Russian with `Accept-Language`.
- Read the bundled guides and sample project through MCP. Run the tests
  against a simulated backend without a Sandbo account.
- The server checks permissions and validates tool arguments and responses.
  `start_upload` requests a single-use address. It does not send your ZIP.

Private calls require the Sandbo backend. This project does not include the
scanner, account system or storage. The server accepts individual JSON-RPC
requests over HTTP, not batches or event streams.
