import { useEffect, useState } from "react";
import { api } from "../api";
import { DataTable } from "./DataTable";

// Admin views (M6): document inventory and the redacted audit log. Shown only to roles
// with the matching platform permission; the API checks the permission again and audits
// every view. Nothing here is content: references, titles, IDs and decisions only.

interface DocumentRow {
  collection: string;
  classification: string;
  doc_ref: string;
  title: string;
  chunk_count: number;
  ingested_at: string;
}

interface AuditEventRow {
  id: number;
  ts: string;
  event_type: string;
  resource: string | null;
  decision: string;
  reason: string | null;
  username: string | null;
}

interface AuditView {
  events: AuditEventRow[];
  chain_head: { id: number; hash: string } | null;
  last_checkpoint: { event_id: number; written_at: string } | null;
  retention_enabled: boolean;
}

export function Admin({ permissions }: { permissions: string[] }) {
  const canDocs = permissions.includes("knowledge:manage");
  const canAudit = permissions.includes("audit:read");
  const [docs, setDocs] = useState<DocumentRow[] | null>(null);
  const [audit, setAudit] = useState<AuditView | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (canDocs)
      api<{ documents: DocumentRow[] }>("/v1/admin/documents")
        .then((r) => setDocs(r.documents))
        .catch((e: Error) => setError(e.message));
    if (canAudit)
      api<AuditView>("/v1/admin/audit?limit=50")
        .then(setAudit)
        .catch((e: Error) => setError(e.message));
  }, [canDocs, canAudit]);

  if (!canDocs && !canAudit) return null;
  return (
    <section className="card">
      <h2>Administration</h2>
      {error && <p className="error">{error}</p>}
      {docs && (
        <>
          <h3>Documents ({docs.length})</h3>
          <DataTable
            columns={["collection", "classification", "doc_ref", "title", "chunk_count", "ingested_at"]}
            labels={["Collection", "Classification", "Ref", "Title", "Chunks", "Ingested"]}
            rows={docs.map((d) => [d.collection, d.classification, d.doc_ref, d.title, d.chunk_count, d.ingested_at])}
            truncated={false}
          />
        </>
      )}
      {audit && (
        <>
          <h3>Audit log (latest {audit.events.length})</h3>
          <p className="muted">
            Tamper-evident, not immutable. Chain head: event {audit.chain_head?.id ?? "–"}; last signed
            checkpoint: event {audit.last_checkpoint?.event_id ?? "–"}
            {audit.last_checkpoint ? ` (${audit.last_checkpoint.written_at})` : ""}. Content retention:{" "}
            {audit.retention_enabled ? "ON" : "off"}.
          </p>
          <DataTable
            columns={["id", "ts", "username", "event_type", "resource", "decision", "reason"]}
            labels={["#", "Time", "User", "Event", "Resource", "Decision", "Reason"]}
            rows={audit.events.map((e) => [e.id, e.ts, e.username, e.event_type, e.resource, e.decision, e.reason])}
            truncated={false}
          />
        </>
      )}
    </section>
  );
}
