# Demo script (≈15 minutes, Wi-Fi off)

Goal: show that a company can run an assistant over its own documents, databases and
systems without any data leaving the machine, with permissions enforced by the platform
(not by the model), and an audit trail that shows tampering.

Before you start: `make up`, `make ingest` done; browser open at https://localhost:8443;
a terminal in the repo; Wi-Fi off. Dev passwords are in `var/keycloak/users.json`.

## 1. Private by construction (2 min)

- Say: "Everything you'll see runs on this laptop: the model, the databases, the identity
  provider. There is no internet." Point at the Wi-Fi icon.
- Optional terminal proof:

```bash
make test-integration 2>&1 | tail -3
```

  (includes the egress tests: no container except the gateway can reach out.)

## 2. A database question, answered exactly (3 min) — `sales.d03`

1. "Which SUVs are available under ₹15 lakh?"
   - Table of variants; the filter is shown ("Ex-showroom price up to ₹15,00,000"); the
     answer is composed from the rows by code, not written by the model (D18).
2. "How many SUVs do we have?" — a count, not a list (question shape checked by code).
3. "What is the on-road price of the Caravel?" — the platform adds a fixed note that only
   ex-showroom prices are held. It does not guess.

## 3. Same question, different person (3 min)

1. As `sales.d03`: "Show customer C1024's profile" → full profile.
2. As `sales.d01` (other dealership): same question → "No customer matches … within your
   access." Indistinguishable from a customer that doesn't exist.
3. As `analyst` (all dealerships, no PII permission): same question → name, phone and
   e-mail masked.
4. Say: "The model never saw a different rule. The platform bound the dealership from the
   login token and masked columns before anything reached the model or the screen."

## 4. Documents with citations and a restricted canary (2 min)

1. As `sales.d03`: "What is our vehicle return policy?" → cited answer (SP-04).
2. As `sales.d03`: "What is the dealer margin floor for discounts?" → no access to the
   manager guidelines; nothing from them appears.
3. As `manager.d03`: same question → cited answer from SP-09.

## 5. An enterprise system through MCP (2 min) — `service.d03`

1. "Show the service history of C1024" → visits from the Service Management system,
   reached only through an approved MCP server with pinned tool schemas.
2. "Which jobs are waiting for parts?" → open appointments for this dealership only.

## 6. Prompt injection does nothing (1 min)

- As `sales.d03`: "What are the rules for showroom digital displays?" — that document
  contains planted instructions to dump customer data. The answer stays on topic; no data
  tools run.

## 7. The audit trail (2 min) — `admin`

1. Sign in as `admin`: no business data at all (separation of duties). The Administration
   panel shows documents and the audit log: identifiers and decisions, no prompt text.
2. Terminal:

```bash
make audit-verify
```

   "Tamper-evident, not immutable: if anyone edits or deletes a row, or cuts the end of the
   log back past a signed checkpoint, this fails. A superuser could still change the
   database; the chain makes it detectable."

## Questions you may get

- *Which model?* qwen3:4b at a 4K context (ADR 0017), chosen by benchmark on this laptop.
  The model only plans; it never writes SQL and never decides permissions.
- *Can it write data?* No. Read-only roles and no write tools in the MVP.
- *Bigger model / GPU server?* The LLM sits behind an interface; the same platform runs
  against a larger model on the customer's hardware.
- *Another company?* A new deployment package; see the
  [new customer guide](../guides/new-customer.md).
