import test from "node:test";
import assert from "node:assert/strict";
import { createEventParser, readEventStream } from "../src/lib/sse.mjs";
test("fragmented CRLF, multiline data, persistent ids, incomplete EOF", () => {
  const events = [],
    p = createEventParser((e) => events.push(e));
  for (const c of "id: abc:1\r\nevent: snapshot\r\ndata: first\r\ndata: second\r\n\r\n:ping\n\nevent: update\ndata: third\n\ndata: torn")
    p.push(c);
  p.finish();
  assert.deepEqual(events, [
    { id: "abc:1", event: "snapshot", data: "first\nsecond" },
    { id: "abc:1", event: "update", data: "third" },
  ]);
});
test("UTF8 byte fragmentation and release reader", async () => {
  const bytes = new TextEncoder().encode("event: update\ndata: 복학\n\n");
  let i = 0;
  const response = new Response(
    new ReadableStream({
      pull(c) {
        if (i < bytes.length) c.enqueue(bytes.slice(i, (i += 1)));
        else c.close();
      },
    }),
  );
  const events = [];
  await readEventStream(response, (e) => events.push(e));
  assert.equal(events[0].data, "복학");
  assert.equal(response.body.locked, false);
});
test("rejects oversized lines and accumulated frames", () => {
  const p = createEventParser(() => {}, 10);
  assert.throws(() => p.push("data: " + "x".repeat(11) + "\n"));
  const q = createEventParser(() => {}, 10);
  assert.throws(() => q.push("data: 123456\ndata: 123456\n"));
});
