# Changelog

Project: [sandbo-mcp](https://github.com/vlakir/sandbo-mcp)

## 1.0.0 — Release candidate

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
