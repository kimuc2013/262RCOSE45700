import { ApiError } from "./api";
import { readEventStream } from "./sse.mjs";
export type StreamState =
  "connecting" | "connected" | "reconnecting" | "waiting" | "paused" | "error";
type Options = {
  signal: AbortSignal;
  snapshot: (value: any) => void;
  state: (value: StreamState) => void;
  error: (message: string) => void;
};
function wait(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const done = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal.addEventListener("abort", done, { once: true });
  });
}
export async function watchDashboard(
  params: Record<string, string>,
  token: string,
  options: Options,
) {
  let cursor = "",
    failures = 0;
  while (!options.signal.aborted) {
    options.state(failures ? "reconnecting" : "connecting");
    const connection = new AbortController();
    const signal = AbortSignal.any([options.signal, connection.signal]);
    let watchdog: ReturnType<typeof setTimeout>;
    const activity = () => {
      clearTimeout(watchdog);
      watchdog = setTimeout(() => connection.abort(), 35000);
    };
    const headerTimeout = setTimeout(() => connection.abort(), 12000);
    try {
      const response = await fetch(
        "/ops/api/stream?" + new URLSearchParams(params),
        {
          headers: {
            Accept: "text/event-stream",
            ...(token ? { Authorization: "Bearer " + token } : {}),
            ...(cursor ? { "Last-Event-ID": cursor } : {}),
          },
          cache: "no-store",
          credentials: "same-origin",
          signal,
        },
      );
      clearTimeout(headerTimeout);
      if (!response.ok) throw new ApiError(response.status);
      if (
        !response.headers.get("content-type")?.startsWith("text/event-stream")
      )
        throw Error("서버가 SSE 스트림을 반환하지 않았습니다.");
      activity();
      await readEventStream(
        response,
        (event) => {
          if (options.signal.aborted) return;
          if (event.id) cursor = event.id;
          if (event.event === "snapshot" || event.event === "update") {
            const value = JSON.parse(event.data);
            if (!value.report?.groups || !value.requests?.items)
              throw Error("잘못된 스트림 스냅샷입니다.");
            failures = 0;
            options.snapshot(value);
            options.state("connected");
            options.error("");
          } else if (event.event === "status") {
            options.state("waiting");
            options.error("서버 지표가 준비되기를 기다리는 중입니다.");
          } else if (event.event === "reconnect") options.state("reconnecting");
        },
        activity,
      );
      if (!options.signal.aborted)
        throw Error("스트림이 종료되어 다시 연결합니다.");
    } catch (e: any) {
      if (options.signal.aborted) return;
      if (e instanceof ApiError && e.status === 401) throw e;
      options.error(
        e?.name === "AbortError"
          ? "스트림 응답이 없어 다시 연결합니다."
          : e.message,
      );
      options.state("reconnecting");
      failures++;
    } finally {
      clearTimeout(headerTimeout);
      clearTimeout(watchdog!);
      connection.abort();
    }
    await wait(
      Math.min(15000, 1000 * 2 ** Math.min(failures - 1, 4)) +
        Math.random() * 250,
      options.signal,
    );
  }
}
