import type { AskEvent, AskOptions, IndexStatus } from "@/types";

export class ApiError extends Error {
  // Assigned in the body rather than as a parameter property: the project has
  // `erasableSyntaxOnly` on, which forbids TypeScript syntax that emits code.
  readonly detail: unknown;

  constructor(message: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.detail = detail;
  }
}

export async function fetchStatus(signal?: AbortSignal): Promise<IndexStatus> {
  try {
    const res = await fetch("/api/status", { signal });
    if (!res.ok) throw new ApiError(`Status request failed (${res.status})`);
    return (await res.json()) as IndexStatus;
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(
      "Cannot reach the API. Is it running? Try `make api`.",
      err,
    );
  }
}

/**
 * Stream an answer.
 *
 * We read the SSE body by hand rather than using EventSource, because
 * EventSource cannot issue a POST and the question does not belong in a URL —
 * it would end up in proxy and server access logs.
 *
 * Frames are `data: {json}\n\n`. A chunk boundary can split a frame anywhere,
 * so the tail of each read is held back in `buffer` until its terminator
 * arrives; dropping that detail truncates answers unpredictably under load.
 */
export async function* streamAsk(
  options: AskOptions,
  signal?: AbortSignal,
): AsyncGenerator<AskEvent> {
  let res: Response;
  try {
    res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal,
      body: JSON.stringify({
        question: options.question,
        k: options.k,
        tiers: options.tiers,
        community_weight: options.communityWeight,
      }),
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") return;
    throw new ApiError("Cannot reach the API. Is it running?", err);
  }

  if (!res.ok || !res.body) {
    throw new ApiError(`The server rejected the request (${res.status}).`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      let boundary: number;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);

        const line = frame.split("\n").find((l) => l.startsWith("data: "));
        if (!line) continue;
        try {
          yield JSON.parse(line.slice(6)) as AskEvent;
        } catch {
          // A malformed frame is not worth killing a half-written answer over.
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
