# ADR 0019: MCP tools are pinned in reviewed config and go through the same gate

- **Status:** Accepted (2026-12-21)
- **Decision ID:** D19 (implements D9 for M4)

## Context
AutoSphere's Service Management system is reached through an MCP server (D9). An MCP
server is customer software: its tool descriptions can carry injected instructions, its
schemas can change after review ("rug pull"), and its results are untrusted. The
architecture (§6.6) required an allowlist, pinned schema hashes, our own descriptions,
validated results and no forwarding of user tokens. M4 had to decide where pins live,
when they are checked, and how data-dependent rules (a service advisor may see a
customer's history only if that customer is theirs in CRM) are expressed without
customer-specific code in the core.

## Decision
- **Platform tools wrap remote tools.** A tool with `source: mcp` is declared in the
  deployment's tool YAML like a SQL tool: description, parameters, permission, row scope,
  columns and presentation are ours. It names an approved `server` and `remote_tool`.
  The server's own descriptions are never shown to the model.
- **Pins live in `mcp_servers.yaml`**, next to the tools, as `sha256:` of the remote tool's
  name and input schema. They change only through a reviewed commit. (§5 sketched pins
  in the platform database; config keeps them in code review and needs no admin UI.)
  `make mcp-pins` prints the live values and marks changes.
- **Checked on every call and in the background.** Each call lists the server's tools in
  the same session and compares the pin and argument compatibility before calling. A
  background check every 5 minutes hides failing tools from the planner and audits every
  status change (`integration.verified`). A mismatch never falls back to anything.
- **Same gate.** Permission → argument validation → platform-bound scope arguments
  (`scope_all`, `scope_value`; not in the model's schema, rejected if supplied) → MCP call
  → result validation → masking → audit. The MCP server and Service API also refuse a call
  that has neither scope argument (defence in depth).
- **Results are a table or nothing.** `{"columns", "rows"}` with declared columns only,
  scalar cells up to 2,000 characters, a byte cap and a row cap. Anything else, and any
  server error, becomes a reason code; error text is not forwarded.
- **Preconditions are generic configuration.** A tool may name another tool that must
  return rows for the same caller first (run through the same gate and audited). Denied
  or empty gives the same neutral empty answer as a missing record; a failing source is
  an error, not an empty answer.
- **Credentials per hop.** The platform holds only the MCP token; the MCP server holds
  only the Service API token; the Service API alone holds its database role. The user's
  JWT is never forwarded. The Service API is on the internal `autosphere` network, which
  the platform is not on; the MCP server is the only bridge, with no egress.

## Consequences
- A server-side schema change disables the affected tool until a person reviews it:
  safe, but it needs a commit to recover. This is intended.
- Three extra HTTP round trips per call (initialise, list, call) on a local network:
  milliseconds, far below model latency.
- `on_behalf_of` from §6.6 is not sent in the MVP: the scope arguments carry what the
  downstream needs, and attribution lives in the platform's audit log. Revisit if a real
  customer system needs per-user attribution.
- Prompt size grows with visible tools: roles that see all four sources get the longest
  planner prompt (about 3,100 tokens by the pessimistic estimate, inside the 3,776 limit).
