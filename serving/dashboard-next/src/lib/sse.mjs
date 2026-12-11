/** Parse framed SSE incrementally. IDs survive heartbeat frames, payloads never execute. */
export function createEventParser(onEvent, maxChars = 2 * 1024 * 1024) {
  let buffer = "",
    data = [],
    name = "message",
    id = "",
    size = 0;
  function line(value) {
    if (value === "") {
      if (data.length) onEvent({ event: name, data: data.join("\n"), id });
      data = [];
      name = "message";
      size = 0;
      return;
    }
    if (value.startsWith(":")) return;
    const index = value.indexOf(":");
    const field = index < 0 ? value : value.slice(0, index);
    let text = index < 0 ? "" : value.slice(index + 1);
    if (text.startsWith(" ")) text = text.slice(1);
    if (field === "data") {
      size += text.length;
      if (size > maxChars) throw Error("SSE frame exceeds limit");
      data.push(text);
    }
    if (field === "event") name = text;
    if (field === "id" && !text.includes("\0")) id = text;
  }
  return {
    push(chunk) {
      buffer += chunk;
      for (;;) {
        const i = buffer.search(/[\r\n]/);
        if (i < 0 || (buffer[i] === "\r" && i === buffer.length - 1)) break;
        const value = buffer.slice(0, i);
        buffer = buffer.slice(
          i + (buffer[i] === "\r" && buffer[i + 1] === "\n" ? 2 : 1),
        );
        line(value);
      }
      if (buffer.length > maxChars) throw Error("SSE line exceeds limit");
    },
    finish() {
      buffer = "";
      data = [];
    }, // Do not publish a torn event at EOF.
  };
}

/** @param {Response} response @param {(event: {event:string,data:string,id:string}) => void} onEvent @param {() => void} activity */
export async function readEventStream(response, onEvent, activity = () => {}) {
  if (!response.body) throw Error("Streaming response body missing");
  const reader = response.body.getReader(),
    decoder = new TextDecoder(),
    parser = createEventParser(onEvent);
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      activity();
      parser.push(decoder.decode(value, { stream: true }));
    }
    parser.push(decoder.decode());
    parser.finish();
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
