import * as React from "react";
import { createRoot } from "react-dom/client";
import { Check, ChevronRight, Copy, RefreshCw, Search } from "lucide-react";
import { Button } from "./components/ui/button";
import { Badge } from "./components/ui/badge";
import { Input } from "./components/ui/input";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  CardFooter,
} from "./components/ui/card";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "./components/ui/select";
import {
  Sheet,
  SheetContent,
  SheetTitle,
  SheetDescription,
} from "./components/ui/sheet";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "./components/ui/tabs";
type Row = {
  id: number;
  ts: number;
  observation_id: string;
  traffic: string;
  tool: string;
  query: string;
  status: string;
  elapsed_ms?: number;
  cache_hit?: boolean;
  retrieval_cache_hit?: boolean;
  semantic_cache_hit?: boolean;
  model_calls?: number;
  shared_model_calls?: number;
  model_calls_complete?: boolean;
  server_version?: string;
  request_id?: string;
  coalesced?: boolean;
};
type Detail = {
  id: number;
  observation_id: string;
  ts: number;
  traffic: string;
  summary: Row;
  request: any;
  response: any;
  privacy: any;
  api_attempts?: any[];
  api_attempts_scope?: string;
};
const failed = new Set([
  "error",
  "cancelled",
  "answer_timeout",
  "SERVER_BUSY",
  "QUEUE_TIMEOUT",
]);
const successful = new Set(["answered", "found", "evidence_available"]);
const tools: Record<string, string> = {
  search_academic_info: "근거 검색",
  answer_academic_question: "답변 생성",
  get_academic_calendar: "학사일정",
};
const stamp = (ts: number) =>
  new Date(ts * 1000).toLocaleTimeString("en-GB", {
    timeZone: "Asia/Seoul",
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
const milliseconds = (v?: number) =>
  v == null
    ? "미확인"
    : v >= 1000
      ? (v / 1000).toFixed(3) + " s"
      : v.toFixed(1) + " ms";
const api = () => (window as any).KURequestAPI;
function Status({ status }: { status: string }) {
  return (
    <Badge
      className={
        failed.has(status)
          ? "request-badge-error"
          : successful.has(status)
            ? "request-badge-ok"
            : "request-badge-review"
      }
    >
      {status}
    </Badge>
  );
}
function callLabel(r: Row) {
  if (r.model_calls_complete !== true)
    return r.model_calls_complete === false ? "미확정" : "미확인";
  const own = r.model_calls ?? "미확인";
  return r.coalesced
    ? `${own} / 공유 ${r.shared_model_calls ?? "미확인"}`
    : own;
}
function cacheLabel(r: Row) {
  return r.cache_hit
    ? "응답 캐시"
    : r.retrieval_cache_hit
      ? "검색 재사용"
      : r.semantic_cache_hit
        ? "의미 캐시"
        : r.coalesced
          ? "요청 공유"
          : "미적중 / 미확인";
}
function CopyButton({
  value,
  label = "복사",
}: {
  value: string;
  label?: string;
}) {
  const [state, setState] = React.useState("");
  return (
    <Button
      className="h-8 px-3 text-xs"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(value);
          setState("복사됨");
        } catch {
          setState("복사 실패");
        }
        setTimeout(() => setState(""), 1800);
      }}
    >
      {state === "복사됨" ? <Check /> : <Copy />}
      {state || label}
    </Button>
  );
}
function JsonView({ value }: { value: any }) {
  const lines = JSON.stringify(value ?? null, null, 2).split("\n");
  return (
    <div
      className="delivery-code"
      tabIndex={0}
      aria-label="줄 번호가 있는 JSON"
    >
      <ol>
        {lines.map((line, i) => (
          <li key={i}>
            <code>{line || " "}</code>
          </li>
        ))}
      </ol>
    </div>
  );
}
function Filter({
  label,
  value,
  onChange,
  items,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  items: [string, string][];
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger aria-label={label} className="w-[155px]">
        <SelectValue />
      </SelectTrigger>
      <SelectContent position="popper" className="request-select-popover">
        {items.map(([v, l]) => (
          <SelectItem key={v} value={v}>
            {l}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
function ActivityBars({ points }: { points: any[] }) {
  const step = Math.max(1, Math.ceil(points.length / 64));
  const bins = [];
  for (let i = 0; i < points.length; i += step) {
    const batch = points.slice(i, i + step);
    bins.push({
      ts: batch[0].ts,
      requests: batch.reduce((n, p) => n + p.requests, 0),
      failures: batch.reduce((n, p) => n + p.failures, 0),
    });
  }
  const max = Math.max(1, ...bins.map((b) => b.requests));
  return (
    <div className="request-activity">
      <svg
        viewBox={`0 0 ${Math.max(bins.length, 1) * 14} 70`}
        preserveAspectRatio="none"
        role="img"
        aria-label="선택 기간의 전체 도구 호출, 빨강은 실패"
      >
        <title>선택 기간 요청량과 실패</title>
        {bins.map((b, i) => {
          const height = (60 * b.requests) / max,
            red = (60 * b.failures) / max;
          return (
            <g key={b.ts}>
              <title>
                {stamp(b.ts)} / 전체 {b.requests}회 / 실패 {b.failures}회
              </title>
              <rect
                x={i * 14}
                y={66 - height}
                width={10}
                height={Math.max(1, height)}
                rx={1}
                fill="var(--muted-foreground)"
                opacity=".45"
              />
              <rect
                x={i * 14}
                y={66 - height}
                width={10}
                height={red}
                rx={1}
                fill="var(--chart-failure)"
              />
            </g>
          );
        })}
      </svg>
      <div className="flex justify-between text-xs text-muted-foreground">
        <span>{bins.length ? stamp(bins[0].ts) : "관측 없음"}</span>
        <span>요청량 / 실패</span>
        <span>
          {bins.length
            ? stamp(points.at(-1).interval_end ?? points.at(-1).ts)
            : ""}{" "}
          KST
        </span>
      </div>
    </div>
  );
}
function DetailPanel({
  detail,
  loading,
  error,
}: {
  detail: Detail | null;
  loading: boolean;
  error: string;
}) {
  const [tab, setTab] = React.useState("request");
  if (loading)
    return (
      <p className="p-8 text-sm text-muted-foreground" role="status">
        요청을 불러오는 중입니다.
      </p>
    );
  if (error)
    return (
      <p className="p-8 request-badge-error" role="alert">
        {error}
      </p>
    );
  if (!detail) return null;
  const r = detail.summary,
    m = detail.response?.metrics ?? {};
  const metrics = {
    ...m,
    observation_id: detail.observation_id,
    log_summary: r,
    physical_api_attempts: detail.api_attempts ?? [],
    physical_api_scope: detail.api_attempts_scope,
  };
  const payload =
    tab === "request"
      ? detail.request
      : tab === "response"
        ? detail.response
        : metrics;
  return (
    <div className="delivery-detail">
      <div className="delivery-detail-title">
        <div>
          <h3>{r.query || tools[r.tool]}</h3>
          <p>
            <code>{r.tool}</code>
          </p>
        </div>
        <CopyButton value={JSON.stringify(payload, null, 2)} label="Copy" />
      </div>
      <div className="delivery-event-id">
        <code>{detail.observation_id}</code>
        <span>version {r.server_version ?? "미확인"}</span>
      </div>
      <div className="delivery-response">
        <span>Response</span>
        <Status status={r.status} />
        <span>in {milliseconds(r.elapsed_ms)}</span>
      </div>
      <div className="delivery-response-preview">
        {detail.response?.answer ||
          detail.response?.message ||
          detail.response?.body ||
          detail.response?.error_type ||
          r.status}
      </div>
      <Tabs value={tab} onValueChange={setTab} className="delivery-tabs">
        <TabsList aria-label="요청 상세 영역">
          <TabsTrigger value="request">입력 Payload</TabsTrigger>
          <TabsTrigger value="response">서버 응답</TabsTrigger>
          <TabsTrigger value="metrics">지표</TabsTrigger>
        </TabsList>
        <TabsContent value="request">
          <JsonView value={detail.request} />
        </TabsContent>
        <TabsContent value="response">
          <JsonView value={detail.response} />
        </TabsContent>
        <TabsContent value="metrics">
          <JsonView value={metrics} />
        </TabsContent>
      </Tabs>
      <details className="delivery-properties">
        <summary>처리 정보</summary>
        <dl>
          <dt>도구 완료 시각</dt>
          <dd>{stamp(detail.ts)} KST</dd>
          <dt>재사용 경로</dt>
          <dd>{cacheLabel(r)}</dd>
          <dt>모델 호출 (자기 / 공유)</dt>
          <dd>{callLabel(r)}</dd>
          <dt>요청 ID</dt>
          <dd>{r.request_id ?? "미확인"}</dd>
          <dt>트래픽</dt>
          <dd>
            {detail.traffic === "experiment"
              ? "통제 실험"
              : "일반 호출 (표식 없음)"}
          </dd>
        </dl>
      </details>
      <p className="delivery-disclosure">
        마스킹된 서버 도구 기록입니다. 클라이언트의 최종 작성 문장은 포함되지
        않습니다.
        {detail.privacy?.private_body_omitted &&
          " 개인정보 관련 본문은 보관하지 않았습니다."}
        {detail.privacy?.truncated &&
          " 일부 내용이 크기 제한으로 축약되었습니다."}
      </p>
    </div>
  );
}
function RequestExplorer() {
  const [filtersOpen, setFiltersOpen] = React.useState(false);
  const [data, setData] = React.useState<any>(null),
    [query, setQuery] = React.useState(""),
    [term, setTerm] = React.useState(""),
    [tool, setTool] = React.useState("all"),
    [outcome, setOutcome] = React.useState("all"),
    [cache, setCache] = React.useState("all"),
    [loading, setLoading] = React.useState(false),
    [error, setError] = React.useState(""),
    [following, setFollowing] = React.useState(true),
    [context, setContext] = React.useState(() => api()?.context() ?? {}),
    [selected, setSelected] = React.useState<Row | null>(null),
    [detail, setDetail] = React.useState<Detail | null>(null),
    [detailLoading, setDetailLoading] = React.useState(false),
    [detailError, setDetailError] = React.useState("");
  const sequence = React.useRef(0),
    detailSeq = React.useRef(0),
    loadRef = React.useRef<(older?: boolean) => void>(() => {}),
    contextRef = React.useRef(context);
  React.useEffect(() => {
    const id = setTimeout(() => setTerm(query), 300);
    return () => clearTimeout(id);
  }, [query]);
  const load = React.useCallback(
    async (older = false) => {
      if (!api()?.context().canRead) return;
      const seq = ++sequence.current;
      if (older) setFollowing(false);
      setLoading(true);
      setError("");
      const ctx = api().context();
      try {
        const next = await api().query({
          hours: ctx.hours,
          traffic: ctx.traffic,
          tool,
          outcome,
          cache,
          q: term,
          limit: "50",
          ...(older && data?.next_before_id
            ? { before_id: String(data.next_before_id) }
            : {}),
        });
        if (seq !== sequence.current) return;
        setData((prev: any) =>
          older
            ? {
                ...next,
                items: [...(prev?.items ?? []), ...next.items].filter(
                  (v: Row, i: number, a: Row[]) =>
                    a.findIndex((x) => x.id === v.id) === i,
                ),
              }
            : next,
        );
        if (older) setFollowing(false);
      } catch (e: any) {
        if (seq === sequence.current) setError(e.message);
      } finally {
        if (seq === sequence.current) setLoading(false);
      }
    },
    [tool, outcome, cache, term, data?.next_before_id],
  );
  loadRef.current = load;
  React.useEffect(() => {
    setFollowing(true);
    loadRef.current();
  }, [tool, outcome, cache, term, context.hours, context.traffic]);
  React.useEffect(() => {
    const update = () => {
      const ctx = api().context();
      const changed =
        ctx.hours !== contextRef.current.hours ||
        ctx.traffic !== contextRef.current.traffic;
      contextRef.current = ctx;
      setContext(ctx);
      if (following && !changed) loadRef.current();
    };
    const pause = () => setContext(api().context());
    window.addEventListener("ku:metrics-updated", update);
    window.addEventListener("ku:pause-updated", pause);
    return () => {
      window.removeEventListener("ku:metrics-updated", update);
      window.removeEventListener("ku:pause-updated", pause);
    };
  }, [following]);
  async function open(row: Row) {
    const seq = ++detailSeq.current;
    setSelected(row);
    setDetail(null);
    setDetailError("");
    setDetailLoading(true);
    try {
      const d = await api().query({ hours: "24", id: row.observation_id });
      if (seq === detailSeq.current) setDetail(d);
    } catch (e: any) {
      if (seq === detailSeq.current) setDetailError(e.message);
    } finally {
      if (seq === detailSeq.current) setDetailLoading(false);
    }
  }
  const rows: Row[] = data?.items ?? [];
  const points = context.points ?? [];
  const calls = points.reduce((n: number, p: any) => n + p.requests, 0),
    failures = points.reduce((n: number, p: any) => n + p.failures, 0);
  const activeFilters = [tool, outcome, cache].filter(
    (v) => v !== "all",
  ).length;
  return (
    <Card data-request-explorer className="delivery-console">
      <CardHeader className="delivery-console-header">
        <div className="delivery-endpoint-title">
          <div>
            <CardTitle>학사정보 MCP</CardTitle>
            <CardDescription>
              요청 활동 <span>·</span> Streamable HTTP <span>·</span>{" "}
              {context.paused ? "갱신 정지" : following ? "Live" : "이전 기록"}
            </CardDescription>
          </div>
          <Button
            aria-label="요청 목록 갱신"
            onClick={() => {
              setFollowing(true);
              load();
            }}
            className="delivery-refresh"
          >
            <RefreshCw className={loading ? "animate-spin" : ""} />
          </Button>
        </div>
        <div className="delivery-counts">
          <span>{calls.toLocaleString("ko-KR")} requests</span>
          <span>
            <i />
            {failures.toLocaleString("ko-KR")} failed
          </span>
        </div>
        <ActivityBars points={points} />
      </CardHeader>
      <CardContent className="delivery-list-content">
        <div className="delivery-list-heading">
          <h3>최근 요청</h3>
          <div className="delivery-list-actions">
            <div className="delivery-search">
              <Search className="size-4" />
              <Input
                aria-label="질문 또는 관측 ID 검색"
                placeholder="질문 검색"
                value={query}
                maxLength={200}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
            <Button
              aria-expanded={filtersOpen}
              onClick={() => setFiltersOpen((v) => !v)}
              className="delivery-filter-toggle"
            >
              필터{activeFilters > 0 && ` ${activeFilters}`}
            </Button>
          </div>
        </div>
        {filtersOpen && (
          <div className="delivery-filters">
            <Filter
              label="요청 도구"
              value={tool}
              onChange={setTool}
              items={[["all", "모든 도구"], ...Object.entries(tools)]}
            />
            <Filter
              label="요청 결과"
              value={outcome}
              onChange={setOutcome}
              items={[
                ["all", "모든 결과"],
                ["success", "정상 반환"],
                ["failure", "오류 / 시간 초과"],
                ["review", "보류 / 확인 필요"],
              ]}
            />
            <Filter
              label="요청 캐시"
              value={cache}
              onChange={setCache}
              items={[
                ["all", "모든 캐시 상태"],
                ["hit", "응답 / 검색 재사용"],
                ["miss", "캐시 미적중"],
                ["model_free", "모델 무호출"],
              ]}
            />
          </div>
        )}
        {error && (
          <p role="alert" className="request-error">
            {error} 기존 목록은 최신 데이터가 아닙니다.
          </p>
        )}
        <div className="delivery-list" aria-label="최근 MCP 요청">
          {rows.map((r) => (
            <button
              type="button"
              key={r.observation_id}
              data-observation-id={r.observation_id}
              className={
                "delivery-row" +
                (selected?.observation_id === r.observation_id
                  ? " is-selected"
                  : "")
              }
              onClick={() => open(r)}
              aria-label={`요청 상세: ${r.query || tools[r.tool]}`}
            >
              <span
                className={
                  "delivery-status " +
                  (failed.has(r.status)
                    ? "delivery-status-error"
                    : successful.has(r.status)
                      ? "delivery-status-ok"
                      : "delivery-status-review")
                }
                title={r.status}
              >
                {r.status === "answer_timeout"
                  ? "시간 초과"
                  : failed.has(r.status)
                    ? "오류"
                    : successful.has(r.status)
                      ? "정상"
                      : "보류"}
              </span>
              <span className="delivery-question">
                <span>{r.query || "행사명 없음"}</span>
                <small>{tools[r.tool] || r.tool}</small>
              </span>
              <span className="delivery-latency">
                {milliseconds(r.elapsed_ms)}
              </span>
              <time dateTime={new Date(r.ts * 1000).toISOString()}>
                {stamp(r.ts)}
              </time>
              <ChevronRight className="size-4" />
            </button>
          ))}
        </div>
        {!rows.length && (
          <div className="request-empty">
            {loading
              ? "요청을 불러오는 중입니다."
              : data?.capture?.enabled
                ? "해당하는 요청이 없습니다."
                : "본문 기록이 활성화된 이후의 요청부터 표시됩니다."}
          </div>
        )}
      </CardContent>
      <CardFooter className="delivery-footer">
        <span>
          {data
            ? `${data.matched.toLocaleString("ko-KR")}건 중 ${rows.length}건 표시`
            : "관리자 연결 후 표시"}{" "}
          <span>·</span> {data?.capture?.retention_hours ?? 24}시간 보관{" "}
          <span>·</span> 민감정보 마스킹
        </span>
        {data?.next_before_id && (
          <Button disabled={loading} onClick={() => load(true)}>
            이전 요청 더 보기
          </Button>
        )}
        {!following && (
          <Button
            onClick={() => {
              setFollowing(true);
              load();
            }}
          >
            실시간으로 돌아가기
          </Button>
        )}
      </CardFooter>
      <Sheet
        open={!!selected}
        onOpenChange={(v) => {
          if (!v) {
            detailSeq.current++;
            setSelected(null);
          }
        }}
      >
        <SheetContent className="delivery-inspector">
          <SheetTitle className="sr-only">요청 상세</SheetTitle>
          <SheetDescription className="sr-only">
            요청의 입력과 서버 응답
          </SheetDescription>
          <DetailPanel
            key={selected?.observation_id}
            detail={detail}
            loading={detailLoading}
            error={detailError}
          />
        </SheetContent>
      </Sheet>
    </Card>
  );
}
(window as any).KURequests = {
  init() {
    const el = document.getElementById("request-explorer");
    if (el) createRoot(el).render(<RequestExplorer />);
  },
};
