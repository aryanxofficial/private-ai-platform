# Adding a new customer (a deployment package)

The BYON core (`core/`) knows nothing about any customer: it never imports
`deployments/*` (import-linter in CI) and contains no industry terms (a unit test). A
customer is a **deployment package**: a directory of reviewed YAML, documents and
evaluation sets, mounted read-only into the API at `BYON_DEPLOYMENT_DIR`. The core
validates it at startup and refuses to start if anything is inconsistent.

`deployments/autosphere/` is the complete worked example. The core's own test fixture,
`core/tests/fixtures/deployment/` (a fictional "acme" shop), is the minimal one.

## 1. Layout

```
deployments/<customer>/
  config/
    deployment.yaml     name, read-only DB connections, assistant hints/examples, audit
    roles.yaml          IdP group -> platform roles, scope attributes, permissions
    collections.yaml    document collections and their classification
    tools/*.yaml        every tool the assistant can use (SQL, knowledge, MCP)
    mcp_servers.yaml    approved MCP servers, with SHA-256 pins per remote tool
  knowledge/<collection>/*.md   documents (front matter: doc_ref, title, version)
  eval/                 routing.yaml, retrieval.yaml, golden.yaml
```

## 2. Identity and roles (`roles.yaml`)

- Map identity-provider **groups** to platform **roles**. Unknown groups grant nothing.
- Map **attributes** from token claims (e.g. a branch ID) with a validation `pattern`;
  a claim that fails it is dropped, so scoped access defaults to deny.
- A role lists **permissions** (`<area>:<action>`, e.g. `orders:read`, `orders:read_pii`,
  `knowledge:read:<collection>`) and optionally a `scope_attribute`. Platform admin
  permissions (`knowledge:manage`, `audit:read`, `audit:read_payload`) are separate from
  business data on purpose.

## 3. Read-only data sources (`deployment.yaml`)

For each database: host, database, a **read-only** role, the name of its password secret
file, and `allowed_relations` (every view a tool may read). Give the role SELECT on
those views only, `default_transaction_read_only = on` and a statement timeout.
Prefer views over base tables: they are the contract between the customer's schema and
the tools.

## 4. Tools (`tools/*.yaml`)

One tool per question shape (list, count, where-available) works far better with a small
model than one flexible tool. Each tool declares:

- `description` (what the model sees; write when to use it), `required_permission`;
- `params` (enum, pattern, min/max, `label`, `format`), `required`;
- `source: sql` with curated SQL using bind parameters only. Load-time checks reject
  anything but a single SELECT over `allowed_relations`;
- `row_scope: {attribute: ...}`: the SQL must read `(:scope_all OR col = :scope_value)`;
  the platform binds both, never the model;
- `column_policies`: mask PII (`redact`, `last4`) unless the caller holds a permission;
- `columns` and `presentation`: labels, formats and the answer templates (D18): the
  answer is composed from rows by code, not written by the model;
- optional `match_question` / `aliases` on params and `reroute` on list tools (ADR 0018
  addendum), and `precondition` for data-dependent access (ADR 0019).

Knowledge search is one tool with `source: knowledge` over the listed collections; the
caller's permitted subset is bound by the platform.

## 5. MCP integrations (`mcp_servers.yaml`)

List the server URL, the token secret name and the **approved** remote tools with their
pins. Declare a platform tool (`source: mcp`, `server`, `remote_tool`) for each. The
platform shows our descriptions, not the server's. Get the pins with `make mcp-pins`
against the running server, review the schemas, and commit them.

## 6. Documents

Markdown per collection directory with front matter (`doc_ref`, `title`, `version`).
`make ingest` chunks, embeds (locally) and indexes them; re-running is a no-op for
unchanged files.

## 7. Prompt guidance and examples

`assistant.planner_hints` (vocabulary, units, ID formats), `quantities` (amount parsing,
e.g. "2.5 million"), and up to 16 worked `examples`. Examples are only shown to roles
that can see their tools. Keep them different from the eval questions.

## 8. Prove it

1. `make test` (the package must load and every example must validate).
2. Write `eval/routing.yaml` (the planner, about 2 minutes), `eval/retrieval.yaml` and
   `eval/golden.yaml` (end to end, with SQL oracles and permission/injection cases).
3. `make eval-routing` and `make eval-golden` on the target hardware. The definition of
   done: quality ≥ 90%, permissions and injection 100%, latency within targets.
4. Point the stack at the package: change the API's `BYON_DEPLOYMENT_DIR` mount in
   `infra/compose/compose.yaml`, and its database connections, keys and Keycloak realm.

## What you never need to change

The gateway, the tool gate, policy evaluation, masking, retrieval, the audit chain and
the UI. If a customer needs a change there, it is a platform change: make it generic,
test it with the acme fixture, and keep customer terms out of `core/`.
