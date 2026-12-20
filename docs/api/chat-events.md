# Chat event stream (`POST /api/v1/chat`)

The chat endpoint arrives with the orchestrator in M1, once the model is chosen (O3). The
web client in `web/src/chatEvents.ts` already implements this protocol, so the UI won't
change when it lands.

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
| `token` | `{"text"}` | A piece of the answer text. Rendered as plain text, never as markdown or HTML. |
| `table` | `{"tool", "columns", "rows", "truncated"}` | A tool result, rendered from the rows themselves (§4.2). |
| `citation` | `{"source", "section"}` | A document section the answer used (M2). |
| `notice` | `{"message"}` | Neutral information, e.g. a request outside the user's permissions. |
| `error` | `{"message"}` | The request failed; the message is safe to show. |
| `done` | `{}` | Last event. |

The client drops unknown event types and frames that aren't valid JSON.
