// Server-sent events for /api/v1/chat (protocol in docs/api/chat-events.md).
// EventSource can't send an Authorization header, so the stream is read from fetch().

export type ChatEvent =
  | { type: "meta"; request_id: string; conversation_id: string }
  | { type: "token"; text: string }
  | {
      type: "table";
      tool: string;
      title?: string;
      columns: string[];
      labels?: string[];
      formats?: string[];
      rows: unknown[][];
      truncated: boolean;
      filters?: { label: string; value: string }[];
      notes?: string[];
    }
  | { type: "citation"; source: string; section: string }
  | { type: "notice"; message: string }
  | { type: "error"; message: string }
  | { type: "done" };

const KNOWN = new Set(["meta", "token", "table", "citation", "notice", "error", "done"]);

/** Parses a complete SSE frame ("event: x\ndata: {...}"). Unknown or malformed frames are dropped. */
export function parseFrame(frame: string): ChatEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  if (!KNOWN.has(event)) return null;
  try {
    const payload = data.length ? (JSON.parse(data.join("\n")) as object) : {};
    return { ...payload, type: event } as ChatEvent;
  } catch {
    return null;
  }
}

/** Splits a byte stream into SSE frames (separated by a blank line). */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<ChatEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let index: number;
    while ((index = buffer.indexOf("\n\n")) >= 0) {
      const parsed = parseFrame(buffer.slice(0, index));
      buffer = buffer.slice(index + 2);
      if (parsed) yield parsed;
    }
  }
  const tail = buffer.trim() ? parseFrame(buffer) : null;
  if (tail) yield tail;
}
