import { describe, expect, it } from "vitest";
import { readSse, SseParser } from "@/lib/sse";

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

describe("SseParser", () => {
  it("parses events split across chunks", () => {
    const text = 'event: progress\ndata: {"classified":5,"total":20}\n\nevent: done\ndata: {}\n\n';
    for (let cut = 0; cut <= text.length; cut++) {
      const parser = new SseParser();
      const found = [...parser.push(text.slice(0, cut)), ...parser.push(text.slice(cut))];
      expect(found, `cut at ${cut}`).toEqual([
        { event: "progress", data: '{"classified":5,"total":20}' },
        { event: "done", data: "{}" },
      ]);
    }
  });

  it("reads every line ending of the format", () => {
    const text = "event: a\r\ndata: 1\r\n\r\nevent: b\rdata: 2\r\revent: c\ndata: 3\n\n";
    for (let cut = 0; cut <= text.length; cut++) {
      const parser = new SseParser();
      const found = [...parser.push(text.slice(0, cut)), ...parser.push(text.slice(cut))];
      expect(found, `cut at ${cut}`).toEqual([
        { event: "a", data: "1" },
        { event: "b", data: "2" },
        { event: "c", data: "3" },
      ]);
    }
  });

  it("ignores keep-alive comments and reads a null conclusion", () => {
    const parser = new SseParser();

    const found = parser.push(": ping\n\nevent: conclusion\ndata: null\n\n: ping\n\n");

    expect(found).toEqual([{ event: "conclusion", data: "null" }]);
  });

  it("joins the data lines of one event and names an unnamed event message", () => {
    const parser = new SseParser();

    expect(parser.push("data: one\ndata:two\n\n")).toEqual([
      { event: "message", data: "one\ntwo" },
    ]);
  });

  it("does not send an event that is not finished", () => {
    const parser = new SseParser();

    expect(parser.push("event: done\ndata: {}\n")).toEqual([]);
  });
});

describe("readSse", () => {
  it("decodes a character cut between two chunks", async () => {
    const bytes = new TextEncoder().encode('event: summary\ndata: "é€"\n\n');
    const cut = bytes.indexOf(0xc3) + 1; // in the middle of "é"
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, cut));
        controller.enqueue(bytes.slice(cut));
        controller.close();
      },
    });

    const found = [];
    for await (const message of readSse(stream)) found.push(message);

    expect(found).toEqual([{ event: "summary", data: '"é€"' }]);
  });

  it("stops and closes the stream when its signal aborts", async () => {
    let cancelled = false;
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode("event: a\ndata: 1\n\n"));
      },
      cancel: () => void (cancelled = true),
    });
    const controller = new AbortController();

    const found = [];
    for await (const message of readSse(stream, controller.signal)) {
      found.push(message.event);
      controller.abort(); // the stream never ends by itself
    }

    expect(found).toEqual(["a"]);
    expect(cancelled).toBe(true);
  });

  it("yields each event of a stream in order", async () => {
    const found = [];
    for await (const message of readSse(
      streamOf(["event: a\ndata: 1\n\nevent: b\nda", "ta: 2\n\n"]),
    ))
      found.push(message.event);

    expect(found).toEqual(["a", "b"]);
  });
});
