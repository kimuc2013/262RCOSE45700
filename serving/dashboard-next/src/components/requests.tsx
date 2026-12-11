"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronRight,
  RefreshCw,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import { Button } from "./arc/button/button";
import { Badge } from "./arc/badge/badge";
import { Input } from "./arc/input/input";
import { Select } from "./arc/select/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./arc/tabs/tabs";
import { Dialog, DialogContent } from "./arc/dialog/dialog";
import { CopyButton } from "./arc/copy-button/copy-button";
import { JsonViewer } from "./arc/json-viewer/json-viewer";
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
  const max = Math.max(1, ...points.map((p) => p.requests));
  return (
    <div className="activity-wrap">
      <div className="activity" aria-label="요청 활동, 분홍색은 실패">
        {points.map((p, i) => (
          <div
            className="activity-bin"
            key={i}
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
        <span>{points.length ? clock(points[0].ts) : "관측 없음"}</span>
        <span>요청량 / 실패</span>
        <span>
          {points.length ? clock(points.at(-1).interval_end) : "—"} KST
        </span>
      </div>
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
}: {
  request: RequestAPI;
  hours: string;
  traffic: string;
  paused: boolean;
  updatedAt: number;
  points: any[];
  canRead: boolean;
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
  const seq = useRef(0),
    detailSeq = useRef(0),
    olderBusy = useRef(false);
  useEffect(() => {
    const t = setTimeout(() => setTerm(q), 300);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    setFollowing(true);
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
  return (
    <section className="request-console" aria-label="실시간 요청 탐색">
      <div className="endpoint-header">
        <div>
          <h2>학사정보 MCP</h2>
          <p>
            Streamable HTTP <span className="separator">/</span>{" "}
            {paused ? "갱신 정지" : following ? "Live deliveries" : "이전 기록"}
          </p>
        </div>
        <Button
          variant="ghost"
          aria-label="요청 목록 갱신"
          onClick={() => {
            setFollowing(true);
            setRefresh((v) => v + 1);
          }}
        >
          <RefreshCw size={17} className={loading ? "spin" : ""} />
        </Button>
      </div>
      <div className="activity-counts">
        <span>{calls.toLocaleString("ko-KR")} requests</span>
        <span>
          <i className="failure-key" />
          {failed.toLocaleString("ko-KR")} failed
        </span>
      </div>
      <ActivityBars points={points} />
      <div className="delivery-heading">
        <div>
          <h3>최근 요청</h3>
          <span className="subtle">
            어떤 질문이 들어오고, 어떻게 응답했는지
          </span>
        </div>
        <div className="delivery-controls">
          <Input
            label="질문 또는 관측 ID 검색"
            aria-label="질문 또는 관측 ID 검색"
            placeholder="질문 검색"
            value={q}
            maxLength={200}
            onChange={(e) => setQ(e.target.value)}
          />
          <Button
            variant="secondary"
            aria-expanded={filters}
            onClick={() => setFilters((v) => !v)}
          >
            <SlidersHorizontal size={16} />
            필터
          </Button>
        </div>
      </div>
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
        <p className="error" role="alert">
          {error} 기존 목록은 최신 데이터가 아닙니다.
        </p>
      )}
      <div className="delivery-list" aria-label="최근 MCP 요청">
        {rows.map((r: any) => (
          <button
            type="button"
            className="delivery-row"
            key={r.observation_id}
            data-observation-id={r.observation_id}
            aria-label={`요청 상세: ${r.query || toolNames[r.tool]}`}
            onClick={() => open(r)}
          >
            <Badge
              tone={
                failures.has(r.status)
                  ? "danger"
                  : successes.has(r.status)
                    ? "success"
                    : "warning"
              }
            >
              {r.status === "answer_timeout"
                ? "시간 초과"
                : failures.has(r.status)
                  ? "오류"
                  : successes.has(r.status)
                    ? "정상"
                    : "보류"}
            </Badge>
            <span className="delivery-question">
              <span>{r.query || "행사명 없음"}</span>
              <small>{toolNames[r.tool] || r.tool}</small>
            </span>
            <span className="delivery-latency">{duration(r.elapsed_ms)}</span>
            <time dateTime={new Date(r.ts * 1000).toISOString()}>
              {clock(r.ts)}
            </time>
            <ChevronRight size={16} />
          </button>
        ))}
      </div>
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
      <footer className="delivery-footer">
        <span>
          {data
            ? `${data.matched.toLocaleString("ko-KR")}건 중 ${rows.length}건 표시`
            : "연결 대기"}{" "}
          <span className="separator">/</span>{" "}
          {data?.capture?.retention_hours ?? 24}시간 보관{" "}
          <span className="separator">/</span> 민감정보 마스킹
        </span>
        <div>
          {data?.next_before_id && (
            <Button variant="ghost" disabled={loading} onClick={older}>
              이전 요청 더 보기
            </Button>
          )}
          {!following && (
            <Button
              variant="secondary"
              onClick={() => {
                setFollowing(true);
                setRefresh((v) => v + 1);
              }}
            >
              실시간으로 돌아가기
            </Button>
          )}
        </div>
      </footer>
      <Dialog
        open={!!selected}
        onOpenChange={(v) => {
          if (!v) {
            ++detailSeq.current;
            setSelected(null);
          }
        }}
      >
        <DialogContent
          className="request-inspector"
          title="요청 상세"
          description="마스킹된 입력과 서버 반환 결과"
        >
          <div className="inspector-content">
            {detailError ? (
              <p role="alert" className="error">
                {detailError}
              </p>
            ) : !detail ? (
              <p role="status" className="empty">
                요청을 불러오는 중입니다.
              </p>
            ) : (
              <>
                <div className="detail-title">
                  <div>
                    <h3>
                      {detail.summary.query || toolNames[detail.summary.tool]}
                    </h3>
                    <code>{detail.summary.tool}</code>
                  </div>
                  <CopyButton
                    value={JSON.stringify(payload, null, 2)}
                    label="Copy"
                  />
                </div>
                <p className="observation">
                  <code>{detail.observation_id}</code>
                  <span>
                    version {detail.summary.server_version ?? "미확인"}
                  </span>
                </p>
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
                <div className="response-preview">
                  {detail.response?.answer ||
                    detail.response?.message ||
                    detail.response?.body ||
                    detail.response?.error_type ||
                    detail.summary.status}
                </div>
                <Tabs value={tab} onValueChange={setTab}>
                  <TabsList aria-label="요청 상세 영역">
                    <TabsTrigger value="request">입력 Payload</TabsTrigger>
                    <TabsTrigger value="response">서버 응답</TabsTrigger>
                    <TabsTrigger value="metrics">지표</TabsTrigger>
                  </TabsList>
                  {["request", "response", "metrics"].map((value) => (
                    <TabsContent value={value} key={value}>
                      <JsonViewer
                        data={
                          value === "request"
                            ? detail.request
                            : value === "response"
                              ? detail.response
                              : metrics
                        }
                        defaultExpandDepth={2}
                        maxHeight="55vh"
                        label={
                          value === "request"
                            ? "입력 JSON"
                            : value === "response"
                              ? "서버 응답 JSON"
                              : "지표 JSON"
                        }
                      />
                    </TabsContent>
                  ))}
                </Tabs>
                <p className="subtle disclosure">
                  클라이언트의 최종 작성 문장은 포함하지 않습니다.
                  {detail.privacy?.private_body_omitted
                    ? " 개인정보 관련 본문은 보관하지 않았습니다."
                    : ""}
                  {detail.privacy?.truncated
                    ? " 크기 제한으로 일부 내용이 축약되었습니다."
                    : ""}
                </p>
              </>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </section>
  );
}
