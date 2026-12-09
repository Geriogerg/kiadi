// Server-sent events read from a fetch response (roadmap S12). EventSource is not used: it
// cannot read the status of a refused stream (404, 409, 429), and it opens the stream again by
// itself when the connection ends, which the API counts as one more search.

export interface SseMessage {
  event: string;
  data: string;
}

/** Reads the text of an event stream, chunk by chunk, whatever the cuts between chunks. */
export class SseParser {
  private line = "";
  private event = "";
  private data: string[] = [];
  private afterCarriageReturn = false;

  /** The events that `chunk` completes. */
  push(chunk: string): SseMessage[] {
    const found: SseMessage[] = [];
    for (const char of chunk) {
      if (this.afterCarriageReturn) {
        this.afterCarriageReturn = false;
        if (char === "\n") continue; // the second half of a CRLF
      }
      if (char !== "\r" && char !== "\n") {
        this.line += char;
        continue;
      }
      this.afterCarriageReturn = char === "\r";
      const message = this.endLine();
      if (message !== null) found.push(message);
    }
    return found;
  }

  private endLine(): SseMessage | null {
    const line = this.line;
    this.line = "";
    if (line === "") {
      // A blank line ends an event; one without data (a comment alone) is not an event.
      const message =
        this.data.length > 0
          ? { event: this.event || "message", data: this.data.join("\n") }
          : null;
      this.event = "";
      this.data = [];
      return message;
    }
    if (line.startsWith(":")) return null; // a comment: the keep-alive ping
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") this.event = value;
    else if (field === "data") this.data.push(value);
    return null;
  }
}

/**
 * The events of a response body, in order, until the stream ends. When `signal` aborts, the
 * body is cancelled: the connection closes and the reading stops, whatever it was waiting for.
 */
export async function* readSse(
  body: ReadableStream<Uint8Array>,
  signal?: AbortSignal,
): AsyncGenerator<SseMessage> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const parser = new SseParser();
  // Cancelling a body that already failed rejects: there is nothing left to close then.
  const cancel = () => void reader.cancel().catch(() => {});
  signal?.addEventListener("abort", cancel, { once: true });
  try {
    if (signal?.aborted) cancel();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      yield* parser.push(decoder.decode(value, { stream: true }));
    }
  } finally {
    signal?.removeEventListener("abort", cancel);
    reader.releaseLock();
  }
}
