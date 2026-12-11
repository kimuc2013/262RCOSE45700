"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowUpRight,
  Info,
  KeyRound,
  Moon,
  Pause,
  Play,
  RefreshCw,
  Sun,
  Unplug,
} from "lucide-react";
import { Button } from "./arc/button/button";
import { Badge } from "./arc/badge/badge";
import { Input } from "./arc/input/input";
import { Select } from "./arc/select/select";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "./arc/tabs/tabs";
import { requestJSON, ApiError } from "@/lib/api";
import { watchDashboard, type StreamState } from "@/lib/stream";
import { RequestExplorer } from "./requests";
import { MetricCharts } from "./metric-charts";
const count = (v: any) =>
  typeof v === "number" ? new Intl.NumberFormat("ko-KR").format(v) : "미확인";
const pct = (v: any) => (typeof v === "number" ? v.toFixed(1) + "%" : "—");
const sec = (v: any) =>
  typeof v === "number" ? (v / 1000).toFixed(3) + " s" : "—";
const time = (v: number) =>
  v
    ? new Date(v).toLocaleTimeString("ko-KR", {
        timeZone: "Asia/Seoul",
        hour12: false,
      })
    : "수신 대기";
function DataTable({
  title,
  note,
  head,
  rows,
}: {
  title: string;
  note: string;
  head: string[];
  rows: any[][];
}) {
  return (
    <section className="diagnostic">
      <h3>{title}</h3>
      <p className="subtle">{note}</p>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              {head.map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map((v, j) => (
                  <td key={j}>{v}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && (
          <div className="empty">선택 기간에 관측된 기록이 없습니다.</div>
        )}
      </div>
    </section>
  );
}
function Diagnostics({ group }: { group: any }) {
  const a = group.tools?.answer_academic_question;
  const reasons: Record<string, string> = {
    verified_intent_cache_hit: "동일 의도 검증 검색 캐시",
    hit: "의미 캐시 적중",
    below_threshold: "유사도 미달",
    no_compatible_candidate: "조건이 맞는 후보 없음",
    signature_missing: "주제 / 의도 인식 실패",
    ambiguous_sources: "서로 다른 근거 경합",
    disabled: "비활성",
    threshold_policy: "모델 임계값 적용",
    unsupported_retriever: "지원하지 않는 검색기",
    ranked_cache_hit: "검색 순위 캐시 적중",
    response_cache_hit: "응답 캐시 적중",
    coalesced: "동일 요청 병합",
  };
  const tokens = (r: any) =>
    r
      ? `${count(r.reported_sum)} (${r.reported_calls}/${r.all_calls}회 제공)`
      : "미확인";
  return (
    <div className="diagnostics">
      <DataTable
        title="도구별 호출과 캐시"
        note="캐시 비율은 중복될 수 있으며 완료 상태는 정답 판정이 아닙니다."
        head={[
          "도구",
          "호출",
          "상태",
          "응답 캐시",
          "무호출 / 완료 답변",
          "검색 재사용 포함",
          "의미 캐시",
          "공유",
          "전체 p95",
          "answered p95",
          "캐시 p50",
        ]}
        rows={Object.entries(group.tools ?? {}).map(([k, t]: [string, any]) => [
          k,
          t.requests,
          Object.entries(t.statuses ?? {})
            .map(([s, n]) => `${s}: ${n}`)
            .join(", "),
          `${t.cache_hit_rate.count}/${t.requests} (${pct(t.cache_hit_rate.percent)})`,
          t.model_free_response_rate
            ? `${t.model_free_response_rate.count}/${t.model_free_response_rate.denominator} (${pct(t.model_free_response_rate.percent)})`
            : "—",
          pct(t.effective_cache_hit_rate?.percent),
          pct(t.semantic_cache_hit_rate?.percent),
          t.coalesced,
          sec(t.all_latency?.p95_ms),
          sec(t.answered_latency?.p95_ms),
          sec(t.cache_latency?.p50_ms),
        ])}
      />
      <DataTable
        title="모델 무호출 응답"
        note="answered + can_answer=true인 완료 답변 기준. 공유 작업이나 계측 불명확 요청은 무호출로 계산하지 않습니다."
        head={["처리 경로", "완료 답변 수"]}
        rows={Object.entries(a?.model_free_reasons ?? {}).map(([k, n]) => [
          {
            response_cache: "완성 답변 캐시",
            verified_alias_cache: "검증된 질문 별칭",
            direct_source: "공식 항목 직접 조회",
            structured_calendar: "구조화 일정",
            shared_no_model: "모델 없는 작업 공유",
            other_no_model: "기타 모델 없는 조회",
          }[k] ?? k,
          n,
        ])}
      />
      <DataTable
        title="캐시 재사용 진단"
        note="계측 추가 이후의 요청만 집계합니다. 임베딩 재사용 분모는 실제 조회가 관측된 요청입니다."
        head={[
          "도구",
          "처리 사유",
          "임베딩 재사용",
          "단계별 자기 호출 (관측 수)",
        ]}
        rows={Object.entries(group.tools ?? {}).map(([k, t]: [string, any]) => [
          k,
          Object.entries(t.semantic_cache_reasons ?? {})
            .map(([r, n]) => `${reasons[r] ?? r}: ${n}`)
            .join(", ") || "아직 관측 없음",
          t.embedding_cache_hit_rate
            ? `${count(t.embedding_cache_hit_rate.count)}/${count(t.embedding_cache_hit_rate.denominator)}`
            : "미관측",
          Object.entries(t.reported_call_counts ?? {})
            .map(
              ([s, v]: [string, any]) =>
                `${s}: ${v.sum} (${v.reported_requests}건)`,
            )
            .join(", "),
        ])}
      />
      <DataTable
        title="실제 API 작업과 보고된 토큰"
        note="공급자 캐시 토큰은 입력의 일부입니다. 미제공 usage는 미확인으로 표시합니다."
        head={[
          "단계",
          "시도",
          "HTTP / 전송 오류",
          "p95",
          "입력 토큰",
          "출력 토큰",
          "총 토큰",
          "공급자 캐시 토큰",
        ]}
        rows={Object.entries(group.api_stages ?? {}).map(
          ([k, t]: [string, any]) => [
            k,
            t.attempts,
            `${t.http_errors} / ${t.transport_errors}`,
            sec(t.latency?.p95_ms),
            tokens(t.prompt_tokens),
            tokens(t.completion_tokens),
            tokens(t.total_tokens),
            tokens(t.cached_prompt_tokens),
          ],
        )}
      />
    </div>
  );
}
export function Operations() {
  const [hours, setHours] = useState("1"),
    [bucket, setBucket] = useState("5"),
    [traffic, setTraffic] = useState("all"),
    [paused, setPaused] = useState(false),
    [dark, setDark] = useState(false);
  const [report, setReport] = useState<any>(null),
    [updatedAt, setUpdatedAt] = useState(0),
    [error, setError] = useState(""),
    [authNeeded, setAuthNeeded] = useState(false),
    [authVersion, setAuthVersion] = useState(0),
    [refresh, setRefresh] = useState(0),
    [loading, setLoading] = useState(false),
    [keyDraft, setKeyDraft] = useState("");
  const [transport, setTransport] = useState<StreamState>("connecting");
  const [streamRequests, setStreamRequests] = useState<any>(null);
  const secret = useRef(""),
    lastRefresh = useRef(refresh);
  const request = useCallback(
    (
      path: "metrics" | "requests",
      params: Record<string, string>,
      signal?: AbortSignal,
    ) => requestJSON(path, params, secret.current, signal),
    [authVersion],
  );
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);
  useEffect(() => {
    const manual = lastRefresh.current !== refresh;
    lastRefresh.current = refresh;
    if (authNeeded || (paused && !manual)) {
      setLoading(false);
      setTransport(paused ? "paused" : "error");
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setStreamRequests(null);
    void watchDashboard(
      { hours, bucket_minutes: bucket, traffic },
      secret.current,
      {
        signal: controller.signal,
        state: (state) => {
          if (!controller.signal.aborted) {
            setTransport(paused ? "paused" : state);
            if (state === "reconnecting" || state === "waiting")
              setLoading(false);
          }
        },
        error: (message) => {
          if (!controller.signal.aborted) setError(message);
        },
        snapshot: (value) => {
          if (controller.signal.aborted) return;
          setReport(value.report);
          setStreamRequests(value.requests);
          setUpdatedAt(Date.now());
          setLoading(false);
          if (paused) {
            setTransport("paused");
            controller.abort();
          }
        },
      },
    ).catch((e) => {
      if (controller.signal.aborted) return;
      setLoading(false);
      setError(e.message);
      setTransport("error");
      if (e instanceof ApiError && e.status === 401) {
        secret.current = "";
        setReport(null);
        setAuthNeeded(true);
      }
    });
    return () => controller.abort();
  }, [hours, bucket, traffic, paused, refresh, authNeeded, authVersion]);

  function connect() {
    secret.current = keyDraft.trim();
    setKeyDraft("");
    setAuthNeeded(false);
    setAuthVersion((v) => v + 1);
    setRefresh((v) => v + 1);
  }
  function disconnect() {
    secret.current = "";
    setKeyDraft("");
    setReport(null);
    setAuthNeeded(true);
    setAuthVersion((v) => v + 1);
    setError("");
    setLoading(false);
  }
  const group = report?.groups?.[traffic],
    answer = group?.tools?.answer_academic_question;
  const cards = [
    {
      label: "전체 도구 호출",
      value: count(group?.requests),
      note: "선택 기간과 트래픽의 표본 수",
    },
    {
      label: "완성 답변 캐시 적중률",
      value: pct(answer?.cache_hit_rate?.percent),
      note: answer
        ? `${answer.cache_hit_rate.count}/${answer.requests}회, 공유 ${answer.coalesced}회`
        : "아직 답변 도구 호출 없음",
    },
    {
      label: "모델 무호출 응답률",
      value: pct(answer?.model_free_response_rate?.percent),
      note: answer?.model_free_response_rate
        ? `${answer.model_free_response_rate.count}/${answer.model_free_response_rate.denominator} 완료 답변, 계측 ${pct(answer.model_free_measurement_coverage?.percent)}`
        : "아직 완료 답변 없음",
    },
    {
      label: "answered p95",
      value: sec(answer?.answered_latency?.p95_ms),
      note: "정답률 아님, 서버 내부 완료 시간",
    },
    {
      label: "실제 모델 API 시도",
      value: count(group?.physical_api_attempts),
      note: "임베딩, 리랭킹, 생성 및 복구 포함",
    },
  ];
  return (
    <div
      className="operations-shell"
      data-dashboard-framework="next-static-arc"
    >
      <nav className="topbar" aria-label="프로젝트">
        <div className="project-brand">
          <span className="brand-mark">
            <Activity size={18} />
          </span>
          <strong>KU Academic</strong>
          <span className="separator">/</span>
          <span>Operations</span>
        </div>
        <div className="top-actions">
          <Badge
            tone={
              transport === "connected"
                ? "success"
                : error
                  ? "danger"
                  : "neutral"
            }
            dot
          >
            {transport === "connected"
              ? "SSE 연결됨"
              : transport === "reconnecting"
                ? "재연결 중"
                : transport === "paused"
                  ? "일시정지"
                  : transport === "waiting"
                    ? "지표 대기"
                    : "스트림 연결 중"}
          </Badge>
          <Button
            variant="ghost"
            aria-label={dark ? "밝은 테마" : "어두운 테마"}
            onClick={() => setDark((v) => !v)}
          >
            {dark ? <Sun size={17} /> : <Moon size={17} />}
          </Button>
          {secret.current && (
            <Button variant="ghost" onClick={disconnect}>
              <Unplug size={16} />
              연결 해제
            </Button>
          )}
        </div>
      </nav>
      <main className="ops-layout">
        <header className="page-heading">
          <div>
            <p className="eyebrow">TEAM 7 / LIVE OPERATIONS</p>
            <h1>학사정보 MCP 운영 현황</h1>
            <p className="subtle">
              질문부터 서버 응답까지, 한곳에서 확인합니다.
            </p>
          </div>
          <div className="refresh-controls">
            <span className="last-received" role="status">
              {time(updatedAt)} KST
            </span>
            <Button
              variant="secondary"
              onClick={() => setPaused((v) => !v)}
              aria-pressed={paused}
            >
              {paused ? <Play size={15} /> : <Pause size={15} />}{" "}
              {paused ? "자동 갱신 재개" : "일시정지"}
            </Button>
            <Button
              variant="primary"
              onClick={() => setRefresh((v) => v + 1)}
              disabled={loading}
            >
              <RefreshCw size={15} className={loading ? "spin" : ""} />
              지금 갱신
            </Button>
          </div>
        </header>
        <div className="scope-controls">
          <Select
            label="조회 기간"
            value={hours}
            onValueChange={setHours}
            options={[
              { value: "0.25", label: "최근 15분" },
              { value: "1", label: "최근 1시간" },
              { value: "24", label: "최근 24시간" },
            ]}
          />
          <Select
            label="집계 간격"
            value={bucket}
            onValueChange={setBucket}
            options={[
              { value: "1", label: "1분 집계" },
              { value: "5", label: "5분 집계" },
              { value: "15", label: "15분 집계" },
            ]}
          />
          <Select
            label="트래픽 구분"
            value={traffic}
            onValueChange={setTraffic}
            options={[
              { value: "all", label: "전체 호출" },
              { value: "live", label: "일반 호출 (실험 표식 없음)" },
              { value: "experiment", label: "통제 실험" },
            ]}
          />
          <p className="subtle update-policy">
            {paused ? "자동 갱신 정지" : "SSE 실시간 수신"}{" "}
            <span className="separator">/</span> 관리자 전용
          </p>
        </div>
        {authNeeded && (
          <section className="auth-card">
            <KeyRound size={20} />
            <div>
              <h2>관리자 연결</h2>
              <p className="subtle">
                키는 이 탭의 메모리에만 유지됩니다. 팀 테스트 키는 사용할 수
                없습니다.
              </p>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  connect();
                }}
              >
                <Input
                  label="관리자 Bearer 키"
                  type="password"
                  autoComplete="off"
                  value={keyDraft}
                  onChange={(e) => setKeyDraft(e.target.value)}
                />
                <Button
                  type="submit"
                  variant="primary"
                  disabled={!keyDraft.trim()}
                >
                  연결
                </Button>
              </form>
            </div>
          </section>
        )}
        {error && (
          <div className="error connection-error" role="alert">
            {error} {updatedAt ? `마지막 수신 ${time(updatedAt)} KST` : ""}
          </div>
        )}
        <div className="summary-cards">
          {cards.map((c) => (
            <section className="stat-card" key={c.label} data-summary-card>
              <p>{c.label}</p>
              <div className="stat-value">{c.value}</div>
              <small>{c.note}</small>
            </section>
          ))}
        </div>
        <div className="measurement-note">
          <Info size={16} />
          <p>
            시간은 서버 도구 실행 기준입니다. 외부 왕복과 클라이언트의 추가 LLM
            작성은 제외됩니다. <code>answered</code>는 정답 판정이 아닙니다.
          </p>
        </div>
        <Tabs defaultValue="requests" className="workspace-tabs">
          <TabsList aria-label="모니터링 화면">
            <TabsTrigger value="requests">요청 탐색</TabsTrigger>
            <TabsTrigger value="metrics">성능 지표</TabsTrigger>
            <TabsTrigger value="diagnostics">진단</TabsTrigger>
          </TabsList>
          <TabsContent value="requests">
            <RequestExplorer
              request={request}
              hours={hours}
              traffic={traffic}
              paused={paused}
              updatedAt={updatedAt}
              points={group?.series?.points ?? []}
              canRead={!!report && !authNeeded}
              streamRequests={streamRequests}
              streamState={transport}
              serverVersion={report?.server?.server_version}
            />
          </TabsContent>
          <TabsContent value="metrics">
            <MetricCharts
              points={group?.series?.points ?? []}
              hours={hours}
              bucket={bucket}
            />
          </TabsContent>
          <TabsContent value="diagnostics">
            {group ? (
              <Diagnostics group={group} />
            ) : (
              <div className="empty">관리자 연결 후 지표를 표시합니다.</div>
            )}
          </TabsContent>
        </Tabs>
        <footer className="page-footer">
          <span>
            현재 서빙 <code>{report?.server?.server_version ?? "미확인"}</code>{" "}
            <span className="separator">/</span> 계측 유실{" "}
            {count(report?.health_retained_runs?.dropped_events)}건, 기록 실패{" "}
            {count(report?.health_retained_runs?.write_errors)}건
          </span>
          <p>
            빈 구간은 관측 없음입니다. 캐시 비율끼리는 중복될 수 있습니다.
            토큰은 서버 API가 보고한 값이며 외부 에이전트 사용량은 포함하지
            않습니다.
          </p>
        </footer>
      </main>
    </div>
  );
}
