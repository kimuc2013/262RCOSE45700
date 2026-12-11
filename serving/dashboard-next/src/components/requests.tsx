"use client";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type CSSProperties,
} from "react";
import { RefreshCw, Search, SlidersHorizontal, X } from "lucide-react";
import { Button } from "./arc/button/button";
import { Badge } from "./arc/badge/badge";
import { Input } from "./arc/input/input";
import { Select } from "./arc/select/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./arc/tabs/tabs";
import { CopyButton } from "./arc/copy-button/copy-button";
import { CodeBlock } from "./arc/code-block/code-block";
import type { RequestAPI } from "@/lib/api";
const toolNames: Record<string, string> = {
  search_academic_info: "근거 검색",
  answer_academic_question: "답변 생성",
  get_academic_calendar: "학사일정",
};
const failures = new Set([
  "error",
  "cancelled",
  "answer_timeout",
  "SERVER_BUSY",
  "QUEUE_TIMEOUT",
]);
const successes = new Set(["answered", "found", "evidence_available"]);
const clock = (ts: number) =>
  new Date(ts * 1000).toLocaleTimeString("en-GB", {
    timeZone: "Asia/Seoul",
    hour12: false,
  });
const duration = (ms?: number) =>
  ms == null
    ? "미확인"
    : ms >= 1000
      ? `${(ms / 1000).toFixed(3)} s`
      : `${ms.toFixed(1)} ms`;
export function ActivityBars({ points }: { points: any[] }) {
  const bins = [];
  const step = Math.max(1, Math.ceil(points.length / 64));
  for (let i = 0; i < points.length; i += step) {
    const batch = points.slice(i, i + step);
    bins.push({
      ts: batch[0].ts,
      requests: batch.reduce((n, p) => n + p.requests, 0),
      failures: batch.reduce((n, p) => n + p.failures, 0),
    });
  }
  const max = Math.max(1, ...bins.map((p) => p.requests));
  const first = points[0]?.interval_start,
    last = points.at(-1)?.interval_end;
  return (
    <div className="activity-wrap">
      <div
        className="activity"
        role="img"
        aria-label="선택 기간의 실제 요청량, 분홍색은 실패"
        title="선택 기간의 실제 요청량, 분홍색은 실패"
      >
        {bins.map((p) => (
          <div
            className="activity-bin"
            key={p.ts}
            title={`${clock(p.ts)} / ${p.requests}회, 실패 ${p.failures}회`}
          >
            <div
              className="activity-bar"
              style={{ height: `${(100 * p.requests) / max}%` }}
            >
              {p.requests > 0 && p.failures > 0 && (
                <span
                  style={{ height: `${(100 * p.failures) / p.requests}%` }}
                />
              )}
            </div>
          </div>
        ))}
      </div>
      <div className="activity-axis">
        {first != null && last != null ? (
          [0, 0.25, 0.5, 0.75, 1].map((f) => (
            <span key={f}>{clock(first + (last - first) * f).slice(0, 5)}</span>
          ))
        ) : (
          <span>관측 없음</span>
        )}
      </div>
    </div>
  );
}
function PayloadCode({ value }: { value: unknown }) {
  const text = JSON.stringify(value ?? null, null, 2);
  const numbers = text
    .split("\n")
    .map((_, i) => i + 1)
    .join("\\A ");
  return (
    <div
      className="payload-code"
      style={{ "--line-numbers": `"${numbers}"` } as CSSProperties}
    >
      <CodeBlock code={text} language="json" />
    </div>
  );
}
export function RequestExplorer({
  request,
  hours,
  traffic,
  paused,
  updatedAt,
  points,
  canRead,
  serverVersion,
  streamRequests,
  streamState,
}: {
  request: RequestAPI;
  hours: string;
  traffic: string;
  paused: boolean;
  updatedAt: number;
  points: any[];
  canRead: boolean;
  serverVersion?: string;
  streamRequests?: any;
  streamState?: string;
}) {
  const [data, setData] = useState<any>(null),
    [q, setQ] = useState(""),
    [term, setTerm] = useState(""),
    [tool, setTool] = useState("all"),
    [outcome, setOutcome] = useState("all"),
    [cache, setCache] = useState("all");
  const [filters, setFilters] = useState(false),
    [following, setFollowing] = useState(true),
    [refresh, setRefresh] = useState(0),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  const [selected, setSelected] = useState<any>(null),
    [detail, setDetail] = useState<any>(null),
    [detailError, setDetailError] = useState(""),
    [tab, setTab] = useState("request");
  const inspectorId = useId();
  const rowRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const [searchOpen, setSearchOpen] = useState(false);
  const seq = useRef(0),
    detailSeq = useRef(0),
    olderBusy = useRef(false);
  useEffect(() => {
    const t = setTimeout(() => setTerm(q), 300);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    setFollowing(true);
    ++detailSeq.current;
    setSelected(null);
    setDetail(null);
    setDetailError("");
  }, [term, tool, outcome, cache, hours, traffic]);
  const params = { hours, traffic, tool, outcome, cache, q: term, limit: "50" };
  useEffect(() => {
    if (!canRead) {
      setLoading(false);
      setData(null);
      setSelected(null);
      return;
    }
    if (!following) return;
    if (
      streamRequests &&
      tool === "all" &&
      outcome === "all" &&
      cache === "all" &&
      !term
    ) {
      ++seq.current;
      setData(streamRequests);
      setLoading(false);
      setError("");
      return;
    }
    const controller = new AbortController(),
      n = ++seq.current;
    setLoading(true);
    setError("");
    request(
      "requests",
      { hours, traffic, tool, outcome, cache, q: term, limit: "50" },
      controller.signal,
    )
      .then((d) => {
        if (n === seq.current) setData(d);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (n === seq.current) setLoading(false);
      });
    return () => controller.abort();
  }, [
    request,
    hours,
    traffic,
    tool,
    outcome,
    cache,
    term,
    updatedAt,
    refresh,
    following,
    canRead,
    streamRequests,
    streamState,
  ]);
  async function older() {
    if (olderBusy.current || !data?.next_before_id) return;
    olderBusy.current = true;
    setFollowing(false);
    setLoading(true);
    const n = ++seq.current;
    try {
      const d = await request("requests", {
        ...params,
        before_id: String(data.next_before_id),
      });
      if (n === seq.current)
        setData((old: any) => ({
          ...d,
          items: [...old.items, ...d.items].filter(
            (v: any, i: number, a: any[]) =>
              a.findIndex((x) => x.id === v.id) === i,
          ),
        }));
    } catch (e: any) {
      if (n === seq.current) setError(e.message);
    } finally {
      olderBusy.current = false;
      if (n === seq.current) setLoading(false);
    }
  }
  async function open(row: any) {
    const n = ++detailSeq.current;
    setSelected(row);
    setDetail(null);
    setDetailError("");
    setTab("request");
    try {
      const d = await request("requests", {
        hours: "24",
        id: row.observation_id,
      });
      if (n === detailSeq.current) setDetail(d);
    } catch (e: any) {
      if (n === detailSeq.current) setDetailError(e.message);
    }
  }
  const rows = data?.items ?? [],
    calls = points.reduce((n, p) => n + p.requests, 0),
    failed = points.reduce((n, p) => n + p.failures, 0);
  const metrics = detail
    ? {
        ...detail.response?.metrics,
        observation_id: detail.observation_id,
        log_summary: detail.summary,
        physical_api_attempts: detail.api_attempts ?? [],
        physical_api_scope: detail.api_attempts_scope,
      }
    : null;
  const payload =
    tab === "request"
      ? detail?.request
      : tab === "response"
        ? detail?.response
        : metrics;
  function navigate(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number | null = null;
    if (event.key === "ArrowDown") next = Math.min(rows.length - 1, index + 1);
    if (event.key === "ArrowUp") next = Math.max(0, index - 1);
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = rows.length - 1;
    if (next === null || !rows[next]) return;
    event.preventDefault();
    rowRefs.current[next]?.focus({ preventScroll: true });
    rowRefs.current[next]?.scrollIntoView({ block: "nearest" });
    void open(rows[next]);
  }
  return (
    <section
      className="request-console"
      aria-label="실시간 요청 탐색"
      data-log-layout="inline-deliveries"
    >
      <header className="endpoint-header">
        <div>
          <h2>학사정보 MCP</h2>
          <p>
            <span className="endpoint-avatar" aria-hidden="true">
              KU
            </span>
            <span>Streamable HTTP</span>
            <span className="metadata-dot">·</span>
            <span>
              API <code>{serverVersion ?? "미확인"}</code>
            </span>
            <span className="metadata-dot">·</span>
            <span>
              {paused
                ? "갱신 정지"
                : !following
                  ? "이전 기록"
                  : streamState === "connected"
                    ? "Live"
                    : "연결 대기"}
            </span>
          </p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          aria-label="요청 목록 갱신"
          onClick={() => {
            setFollowing(true);
            setRefresh((v) => v + 1);
          }}
        >
          <RefreshCw size={15} className={loading ? "spin" : ""} />
        </Button>
      </header>
      <div className="activity-counts">
        <span>{calls.toLocaleString("ko-KR")} requests</span>
        <span>
          <i className="failure-key" />
          {failed.toLocaleString("ko-KR")} failed
        </span>
      </div>
      <ActivityBars points={points} />
      <div className="delivery-workspace">
        <section className="delivery-feed" aria-label="요청 목록">
          <header className="delivery-heading">
            <h3>최근 요청</h3>
            <div className="delivery-controls">
              <Button
                variant="ghost"
                size="sm"
                aria-label="질문 검색"
                aria-expanded={searchOpen}
                onClick={() => setSearchOpen((v) => !v)}
              >
                <Search size={15} />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                aria-label="요청 필터"
                aria-expanded={filters}
                onClick={() => setFilters((v) => !v)}
              >
                <SlidersHorizontal size={15} />
              </Button>
            </div>
          </header>
          {searchOpen && (
            <div className="delivery-search">
              <Input
                label="질문 또는 관측 ID 검색"
                aria-label="질문 또는 관측 ID 검색"
                placeholder="질문 검색"
                value={q}
                maxLength={200}
                onChange={(e) => setQ(e.target.value)}
              />
            </div>
          )}
          {filters && (
            <div className="filter-grid">
              <Select
                label="도구"
                value={tool}
                onValueChange={setTool}
                options={[
                  { value: "all", label: "모든 도구" },
                  ...Object.entries(toolNames).map(([value, label]) => ({
                    value,
                    label,
                  })),
                ]}
              />
              <Select
                label="결과"
                value={outcome}
                onValueChange={setOutcome}
                options={[
                  { value: "all", label: "모든 결과" },
                  { value: "success", label: "정상 반환" },
                  { value: "failure", label: "오류 / 시간 초과" },
                  { value: "review", label: "보류 / 확인 필요" },
                ]}
              />
              <Select
                label="캐시"
                value={cache}
                onValueChange={setCache}
                options={[
                  { value: "all", label: "모든 캐시 상태" },
                  { value: "hit", label: "응답 / 검색 재사용" },
                  { value: "miss", label: "캐시 미적중" },
                  { value: "model_free", label: "모델 무호출" },
                ]}
              />
            </div>
          )}
          {error && (
            <p className="error delivery-error" role="alert">
              {error} 기존 목록은 최신 데이터가 아닙니다.
            </p>
          )}
          <ul className="delivery-list" aria-label="최근 MCP 요청">
            {rows.map((r: any, i: number) => (
              <li key={r.observation_id}>
                <button
                  ref={(el) => {
                    rowRefs.current[i] = el;
                  }}
                  type="button"
                  className="delivery-row"
                  data-observation-id={r.observation_id}
                  data-selected={selected?.observation_id === r.observation_id}
                  aria-current={
                    selected?.observation_id === r.observation_id
                      ? "true"
                      : undefined
                  }
                  aria-controls={inspectorId}
                  aria-label={`요청 상세: ${r.query || toolNames[r.tool]}`}
                  onClick={() => open(r)}
                  onKeyDown={(e) => navigate(e, i)}
                >
                  <Badge
                    tone={
                      failures.has(r.status)
                        ? "danger"
                        : successes.has(r.status)
                          ? "success"
                          : "warning"
                    }
                    title={r.status}
                  >
                    {r.status === "answer_timeout"
                      ? "시간 초과"
                      : failures.has(r.status)
                        ? "오류"
                        : successes.has(r.status)
                          ? "정상"
                          : "보류"}
                  </Badge>
                  <span
                    className="delivery-question"
                    title={r.query || toolNames[r.tool]}
                  >
                    {r.query || toolNames[r.tool]}
                  </span>
                  <span className="delivery-latency">
                    {duration(r.elapsed_ms)}
                  </span>
                  <time dateTime={new Date(r.ts * 1000).toISOString()}>
                    {clock(r.ts)}
                  </time>
                </button>
              </li>
            ))}
          </ul>
          {!rows.length && (
            <div className="empty" role="status">
              {loading
                ? "요청을 불러오는 중입니다."
                : !canRead
                  ? "관리자 연결 후 표시됩니다."
                  : data?.capture?.enabled
                    ? "해당하는 요청이 없습니다."
                    : "본문 기록이 활성화된 이후의 요청부터 표시됩니다."}
            </div>
          )}
          {(data?.next_before_id || !following) && (
            <div className="delivery-pagination">
              {data?.next_before_id && (
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={loading}
                  onClick={older}
                >
                  이전 요청 더 보기
                </Button>
              )}
              {!following && (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    setFollowing(true);
                    setRefresh((v) => v + 1);
                  }}
                >
                  실시간으로 돌아가기
                </Button>
              )}
            </div>
          )}
        </section>
        <section
          className="delivery-inspector-inline"
          id={inspectorId}
          aria-label="요청 상세"
        >
          {!selected ? (
            <div className="inspector-empty">
              요청을 선택하면 입력과 서버 응답을 확인할 수 있습니다.
            </div>
          ) : (
            <>
              <div className="detail-title">
                <div>
                  <h3>{selected.query || toolNames[selected.tool]}</h3>
                  <p>
                    <code>{selected.observation_id}</code>
                    <span className="metadata-dot">·</span>
                    <span>{toolNames[selected.tool]}</span>
                  </p>
                </div>
                <div className="detail-actions">
                  {detail && (
                    <CopyButton
                      value={JSON.stringify(payload, null, 2)}
                      label="Copy"
                    />
                  )}
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label="요청 선택 해제"
                    onClick={() => {
                      ++detailSeq.current;
                      setSelected(null);
                      setDetail(null);
                    }}
                  >
                    <X size={14} />
                  </Button>
                </div>
              </div>
              {detailError ? (
                <p className="error" role="alert">
                  {detailError}
                </p>
              ) : !detail ? (
                <p className="inspector-loading" role="status">
                  요청을 불러오는 중입니다.
                </p>
              ) : (
                <>
                  <div className="response-summary">
                    <span>Response</span>
                    <Badge
                      tone={
                        failures.has(detail.summary.status)
                          ? "danger"
                          : successes.has(detail.summary.status)
                            ? "success"
                            : "warning"
                      }
                    >
                      {detail.summary.status}
                    </Badge>
                    <span>in {duration(detail.summary.elapsed_ms)}</span>
                  </div>
                  <pre className="response-preview">
                    {detail.response?.answer ||
                      detail.response?.error_type ||
                      detail.response?.message ||
                      detail.summary.status}
                  </pre>
                  <Tabs value={tab} onValueChange={setTab}>
                    <TabsList aria-label="요청 상세 영역">
                      <TabsTrigger value="request">Payload</TabsTrigger>
                      <TabsTrigger value="response">서버 응답</TabsTrigger>
                      <TabsTrigger value="metrics">지표</TabsTrigger>
                    </TabsList>
                    {["request", "response", "metrics"].map((value) => (
                      <TabsContent
                        value={value}
                        key={`${detail.observation_id}-${value}`}
                      >
                        <PayloadCode
                          value={
                            value === "request"
                              ? detail.request
                              : value === "response"
                                ? detail.response
                                : metrics
                          }
                        />
                      </TabsContent>
                    ))}
                  </Tabs>
                  <p className="detail-disclosure">
                    서버 {detail.summary.server_version ?? "미확인"}{" "}
                    <span className="metadata-dot">·</span> 마스킹된 서버 반환
                    기록
                    {detail.privacy?.private_body_omitted
                      ? ". 개인정보 관련 본문은 보관하지 않았습니다."
                      : ""}
                    {detail.privacy?.truncated
                      ? ". 일부 내용은 크기 제한으로 축약되었습니다."
                      : ""}
                  </p>
                </>
              )}
            </>
          )}
        </section>
      </div>
      <footer className="delivery-footer">
        <span>
          {data
            ? `${data.matched.toLocaleString("ko-KR")}건 중 ${rows.length}건 표시`
            : "연결 대기"}
          <span className="metadata-dot">·</span>
          {data?.capture?.retention_hours ?? 24}시간 보관
          <span className="metadata-dot">·</span>민감정보 마스킹
        </span>
        <span>활동 차트는 선택 기간 전체 도구 기준입니다.</span>
      </footer>
    </section>
  );
}
