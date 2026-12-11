export class ApiError extends Error {
  constructor(public status: number) {
    super(
      status === 401
        ? "관리자 인증이 필요합니다. 팀 테스트 키로는 조회할 수 없습니다."
        : status === 404
          ? "기록이 없거나 보존 기간이 지났습니다."
          : `조회 실패 (${status}). 기존 화면은 최신 데이터가 아닙니다.`,
    );
  }
}
export type RequestAPI = (
  path: "metrics" | "requests",
  params: Record<string, string>,
  signal?: AbortSignal,
) => Promise<any>;
export async function requestJSON(
  path: "metrics" | "requests",
  params: Record<string, string>,
  token: string,
  signal?: AbortSignal,
) {
  const response = await fetch(
    "/ops/api/" + path + "?" + new URLSearchParams(params),
    {
      cache: "no-store",
      credentials: "same-origin",
      headers: token ? { Authorization: "Bearer " + token } : {},
      signal: signal
        ? AbortSignal.any([signal, AbortSignal.timeout(12000)])
        : AbortSignal.timeout(12000),
    },
  );
  if (!response.ok) throw new ApiError(response.status);
  return response.json();
}
