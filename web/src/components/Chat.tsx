import { useRef, useState } from "react";
import { accessToken } from "../auth";
import { readEvents, type ChatEvent } from "../chatEvents";
import { config } from "../config";
import { DataTable } from "./DataTable";

// D12: the conversation exists only in this component's memory. The last few turns are
// sent with each request; the server stores no message content.

export const HISTORY_TURNS = 6;

interface Turn {
  role: "user" | "assistant";
  text: string;
  tables: Extract<ChatEvent, { type: "table" }>[];
  citations: { source: string; section: string }[];
  notices: string[];
}

export function historyPayload(turns: Turn[]): { role: string; text: string }[] {
  return turns.slice(-HISTORY_TURNS).map((t) => ({ role: t.role, text: t.text }));
}

export function Chat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const conversationId = useRef<string | null>(null);

  function update(fn: (assistant: Turn) => void) {
    setTurns((prev) => {
      const next = [...prev];
      const last = next[next.length - 1];
      if (last) {
        const copy = {
          ...last,
          tables: [...last.tables],
          citations: [...last.citations],
          notices: [...last.notices],
        };
        fn(copy);
        next[next.length - 1] = copy;
      }
      return next;
    });
  }

  async function send(event: React.FormEvent) {
    event.preventDefault();
    const question = input.trim();
    if (!question || busy) return;
    const history = historyPayload(turns);
    setInput("");
    setBusy(true);
    setTurns((prev) => [
      ...prev,
      { role: "user", text: question, tables: [], citations: [], notices: [] },
      { role: "assistant", text: "", tables: [], citations: [], notices: [] },
    ]);
    try {
      const token = await accessToken();
      const response = await fetch(`${config.apiBase}/v1/chat`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token ?? ""}`, "Content-Type": "application/json" },
        body: JSON.stringify({ conversation_id: conversationId.current, message: question, history }),
      });
      if (response.status === 404) {
        update((t) => t.notices.push("The assistant is not enabled on this server."));
        return;
      }
      if (!response.ok || !response.body) {
        update((t) => t.notices.push(`Request failed (${response.status}).`));
        return;
      }
      for await (const ev of readEvents(response.body)) {
        if (ev.type === "meta") conversationId.current = ev.conversation_id;
        else if (ev.type === "token") update((t) => (t.text += ev.text));
        else if (ev.type === "table") update((t) => t.tables.push(ev));
        else if (ev.type === "citation") update((t) => t.citations.push({ source: ev.source, section: ev.section }));
        else if (ev.type === "notice" || ev.type === "error") update((t) => t.notices.push(ev.message));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card chat">
      <h2>Assistant</h2>
      <div className="turns">
        {turns.map((turn, i) => (
          <div key={i} className={`turn ${turn.role}`}>
            {/* Plain text only: no markdown, links or images from model output (§6.7). */}
            {turn.text && <p className="answer">{turn.text}</p>}
            {turn.tables.map((table, j) => (
              <DataTable
                key={j}
                title={table.title}
                columns={table.columns}
                labels={table.labels}
                formats={table.formats}
                rows={table.rows}
                truncated={table.truncated}
                filters={table.filters}
                notes={table.notes}
              />
            ))}
            {turn.citations.length > 0 && (
              <div className="citations">
                <span className="muted small">Sources</span>
                <ul>
                  {turn.citations.map((c) => (
                    <li key={`${c.source}|${c.section}`}>
                      {c.source} · {c.section}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {turn.notices.map((n, j) => (
              <p key={j} className="muted">
                {n}
              </p>
            ))}
          </div>
        ))}
      </div>
      <form onSubmit={send} className="composer">
        <input
          value={input}
          placeholder="Ask about inventory, customers, service or policies"
          maxLength={2000}
          onChange={(e) => setInput(e.target.value)}
        />
        <button type="submit" disabled={busy}>
          Send
        </button>
      </form>
      <p className="muted small">Conversations are kept in this tab only and are cleared when you reload.</p>
    </section>
  );
}
