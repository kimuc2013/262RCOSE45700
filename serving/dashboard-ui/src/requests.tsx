import * as React from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowDown,
  Check,
  ChevronRight,
  Copy,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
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
  const text = JSON.stringify(value ?? null, null, 2);
  return (
    <div className="request-json">
      <div className="request-json-toolbar">
        <span>마스킹된 JSON</span>
        <CopyButton value={text} />
      </div>
      <pre tabIndex={0}>{text}</pre>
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
      <SelectContent position="popper">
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
  if (loading)
    return (
      <p className="p-6 text-sm text-muted-foreground" role="status">
        요청 상세를 불러오는 중입니다.
      </p>
    );
  if (error)
    return (
      <p className="p-6 request-badge-error" role="alert">
        {error}
      </p>
    );
  if (!detail) return null;
  const r = detail.summary;
  const m = detail.response?.metrics ?? {};
  const evidence = detail.response?.evidence ?? [];
  return (
    <div className="request-detail-body">
      <div className="request-detail-meta">
        <Status status={r.status} />
        <Badge>{tools[r.tool] || r.tool}</Badge>
        <span>{milliseconds(r.elapsed_ms)}</span>
        <span>{stamp(detail.ts)} KST</span>
      </div>
      <p className="request-detail-query">{r.query || "행사명 없음"}</p>
      <div className="request-id">
        <code>{detail.observation_id}</code>
        <CopyButton value={detail.observation_id} label="ID 복사" />
      </div>
      <Tabs defaultValue="overview">
        <TabsList aria-label="요청 상세 영역">
          <TabsTrigger value="overview">개요</TabsTrigger>
          <TabsTrigger value="request">입력</TabsTrigger>
          <TabsTrigger value="response">서버 응답</TabsTrigger>
          <TabsTrigger value="metrics">지표</TabsTrigger>
        </TabsList>
        <TabsContent value="overview">
          <div className="request-overview-grid">
            <Card>
              <CardHeader>
                <CardDescription>서버 처리 시간</CardDescription>
              </CardHeader>
              <CardContent>{milliseconds(r.elapsed_ms)}</CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardDescription>모델 호출</CardDescription>
              </CardHeader>
              <CardContent>{callLabel(r)}</CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardDescription>재사용 경로</CardDescription>
              </CardHeader>
              <CardContent>{cacheLabel(r)}</CardContent>
            </Card>
          </div>
          <dl className="request-properties">
            <dt>도구</dt>
            <dd>{r.tool}</dd>
            <dt>서빙 버전</dt>
            <dd>{r.server_version ?? "미확인"}</dd>
            <dt>요청 ID</dt>
            <dd>{r.request_id ?? "미확인"}</dd>
            <dt>트래픽</dt>
            <dd>
              {detail.traffic === "experiment"
                ? "통제 실험"
                : "일반 호출 (표식 없음)"}
            </dd>
            <dt>공유 작업 모델 호출</dt>
            <dd>{r.shared_model_calls ?? "미확인"}</dd>
          </dl>
          {(detail.response?.answer ||
            detail.response?.message ||
            detail.response?.body) && (
            <div className="request-answer">
              <h3>서버 반환 내용</h3>
              <p>
                {detail.response.answer ||
                  detail.response.message ||
                  detail.response.body}
              </p>
            </div>
          )}
          {evidence.length > 0 && (
            <div className="request-answer">
              <h3>반환된 근거</h3>
              {evidence.map((e: any, i: number) => (
                <article key={i}>
                  <div className="text-sm font-medium">
                    {e.doc_title} {e.section && " / " + e.section}
                  </div>
                  <p>{e.text}</p>
                  {/^https?:\/\//.test(e.url ?? "") && (
                    <a href={e.url} target="_blank" rel="noreferrer">
                      원문 열기
                    </a>
                  )}
                </article>
              ))}
            </div>
          )}
          {m.stage_elapsed_ms && (
            <div className="request-answer">
              <h3>단계별 서버 시간</h3>
              <small>
                중첩 구간이 있어 합계가 전체 처리 시간과 다를 수 있습니다.
              </small>
              <dl className="request-properties">
                {Object.entries(m.stage_elapsed_ms).map(([k, v]) => (
                  <React.Fragment key={k}>
                    <dt>{k}</dt>
                    <dd>{milliseconds(v as number)}</dd>
                  </React.Fragment>
                ))}
              </dl>
            </div>
          )}
        </TabsContent>
        <TabsContent value="request">
          <JsonView value={detail.request} />
        </TabsContent>
        <TabsContent value="response">
          <JsonView value={detail.response} />
        </TabsContent>
        <TabsContent value="metrics">
          <JsonView
            value={{
              ...m,
              observation_id: detail.observation_id,
              log_summary: r,
              physical_api_attempts: detail.api_attempts ?? [],
              physical_api_scope: detail.api_attempts_scope,
            }}
          />
        </TabsContent>
      </Tabs>
      <div className="request-detail-foot">
        인증 헤더와 대화 이력은 저장하지 않습니다. 클라이언트가 작성한 최종
        문장은 이 로그에 포함되지 않습니다.
        {detail.privacy?.private_body_omitted &&
          " 개인정보 관련 본문은 생략했습니다."}
        {detail.privacy?.truncated &&
          " 크기 제한으로 일부 필드를 축약했습니다."}
      </div>
    </div>
  );
}
function RequestExplorer() {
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
  return (
    <Card data-request-explorer>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Activity className="size-5" />
              요청 탐색
            </CardTitle>
            <CardDescription className="mt-2">
              어떤 질문이 들어왔고, 서버가 무엇을 반환했는지 확인합니다.
            </CardDescription>
          </div>
          <Badge>
            {context.paused
              ? "자동 갱신 정지"
              : following
                ? "실시간 · 5초 갱신"
                : "이전 요청 조회 중"}
          </Badge>
        </div>
        <ActivityBars points={context.points ?? []} />
      </CardHeader>
      <CardContent>
        <div className="request-filterbar">
          <div className="relative min-w-[220px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-3 size-4 text-muted-foreground" />
            <Input
              aria-label="질문 또는 관측 ID 검색"
              placeholder="질문 또는 관측 ID 검색"
              value={query}
              maxLength={200}
              onChange={(e) => setQuery(e.target.value)}
              className="pl-9"
            />
          </div>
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
          <Button
            aria-label="요청 목록 갱신"
            onClick={() => {
              setFollowing(true);
              load();
            }}
          >
            <RefreshCw className={loading ? "animate-spin" : ""} />
          </Button>
        </div>
        <div className="request-list-meta">
          <span>
            {data
              ? `${data.matched.toLocaleString("ko-KR")}건 일치 / ${rows.length}건 표시`
              : "관리자 연결 후 요청을 조회합니다."}
          </span>
          <span>
            최대 {data?.capture?.retention_hours ?? 24}시간 /{" "}
            {data?.capture?.max_rows ?? 5000}건 보관
          </span>
        </div>
        {error && (
          <p role="alert" className="request-error">
            {error} 기존 목록은 최신 데이터가 아닙니다.
          </p>
        )}
        <div className="request-table-wrap">
          <table className="request-table">
            <thead>
              <tr>
                <th>결과</th>
                <th>질문 / 도구</th>
                <th>재사용</th>
                <th>모델 호출</th>
                <th>서버 시간</th>
                <th>도구 완료 시각 (KST)</th>
                <th>
                  <span className="sr-only">상세</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr
                  key={r.observation_id}
                  data-observation-id={r.observation_id}
                  onClick={() => open(r)}
                >
                  <td>
                    <Status status={r.status} />
                  </td>
                  <td className="request-query">
                    <button
                      type="button"
                      className="request-query-button"
                      aria-label={`요청 상세: ${r.query || tools[r.tool]}`}
                    >
                      <span>{r.query || "행사명 없음"}</span>
                      <small>
                        {tools[r.tool] || r.tool}{" "}
                        <code>{r.observation_id.slice(0, 8)}</code>
                      </small>
                    </button>
                  </td>
                  <td>
                    <Badge>{cacheLabel(r)}</Badge>
                  </td>
                  <td>{callLabel(r)}</td>
                  <td>{milliseconds(r.elapsed_ms)}</td>
                  <td>{stamp(r.ts)}</td>
                  <td>
                    <ChevronRight className="size-4 text-muted-foreground" />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!rows.length && (
            <div className="request-empty">
              {loading
                ? "요청 목록을 불러오는 중입니다."
                : data?.capture?.enabled
                  ? "선택한 조건에 해당하는 요청이 없습니다."
                  : "본문 기록이 활성화된 이후의 요청부터 표시됩니다. 과거 질문 본문은 저장되어 있지 않습니다."}
            </div>
          )}
        </div>
      </CardContent>
      <CardFooter className="flex flex-wrap justify-between gap-3 text-xs text-muted-foreground">
        <span>
          민감정보 마스킹 / 대화 이력 미보관 / answered는 정답 판정이 아닙니다.
        </span>
        {data?.next_before_id && (
          <Button
            className="h-8 text-xs"
            disabled={loading}
            onClick={() => load(true)}
          >
            <ArrowDown />
            이전 요청 더 보기
          </Button>
        )}
        {!following && (
          <Button
            className="h-8 text-xs"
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
        <SheetContent>
          <div className="request-sheet-heading">
            <SheetTitle className="text-lg font-semibold">요청 상세</SheetTitle>
            <SheetDescription className="mt-2 text-sm text-muted-foreground">
              MCP 도구의 입력과 서버 반환 결과
            </SheetDescription>
          </div>
          <DetailPanel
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
