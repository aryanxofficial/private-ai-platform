import { describe, expect, it } from "vitest";
import { parseFrame, readEvents, type ChatEvent } from "./chatEvents";

function stream(chunks: string[]): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const c of chunks) controller.enqueue(enc.encode(c));
      controller.close();
    },
  });
}

describe("parseFrame", () => {
  it("parses a known event", () => {
    expect(parseFrame('event: token\ndata: {"text":"Hi"}')).toEqual({ type: "token", text: "Hi" });
  });
  it("drops unknown events and bad JSON", () => {
    expect(parseFrame('event: exfiltrate\ndata: {"url":"http://evil"}')).toBeNull();
    expect(parseFrame("event: token\ndata: {nope")).toBeNull();
  });
  it("lets the event name win over a type field in the payload", () => {
    expect(parseFrame('event: token\ndata: {"type":"table","text":"x"}')).toEqual({ type: "token", text: "x" });
  });
});

describe("readEvents", () => {
  it("reassembles frames split across chunks", async () => {
    const events: ChatEvent[] = [];
    const body = stream(['event: meta\ndata: {"request_id":"r","conv', 'ersation_id":"c"}\n\nevent: tok', 'en\ndata: {"text":"A"}\n\nevent: done\ndata: {}\n\n']);
    for await (const e of readEvents(body)) events.push(e);
    expect(events.map((e) => e.type)).toEqual(["meta", "token", "done"]);
  });
});
