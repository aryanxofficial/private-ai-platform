# Chat event stream (`POST /api/v1/chat`)

Served by the orchestrator (`core/src/byon/orchestrator/pipeline.py`); the web client in
`web/src/chatEvents.ts` reads it. Every response starts with `meta` and ends with `done`.

## Request

```json
{
  "conversation_id": "uuid or null (the server creates one)",
  "message": "Which SUVs are available under ₹15 lakh?",
  "history": [{ "role": "user", "text": "..." }, { "role": "assistant", "text": "..." }]
}
```

`history` holds at most the last 6 turns, as text only (D12, architecture §6.11). It is
untrusted user input: it never grants tools, scopes or collections.

## Response: `text/event-stream`

| Event | Data | Meaning |
|-------|------|---------|
| `meta` | `{"request_id", "conversation_id"}` | First event. Correlates with the audit log. |
| `token` | `{"text"}` | Answer text. For database tools it is one event composed from the rows (D18); for prose tools it streams. Always plain text, never markdown or HTML. |
| `table` | `{"tool", "title", "columns", "labels", "formats", "rows", "truncated", "filters", "notes"}` | A tool result, rendered from the rows. `labels`/`formats` come from the tool's YAML; `filters` are the applied arguments as shown to the user; `notes` are fixed caveats (D18). |
| `citation` | `{"source", "section"}` | A document section the answer used (M2). |
| `notice` | `{"message"}` | Neutral information, e.g. a request outside the user's permissions. |
| `error` | `{"message"}` | The request failed; the message is safe to show. |
| `done` | `{}` | Last event. |

The client drops unknown event types and frames that aren't valid JSON.
