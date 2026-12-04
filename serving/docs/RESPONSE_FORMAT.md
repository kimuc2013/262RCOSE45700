# MCP 응답 경량화

세 도구의 선택 인자 `response_detail`은 기본 `compact`이며 상세 진단이 필요할 때 `full`을 지정한다. 검색 및 답변 처리 이후 MCP 전송 경계에서만 적용한다. 데이터, 모델, 검색 순위, 생성 프롬프트, 캐시 키와 서버 원시 계측은 바꾸지 않는다.

- compact: 텍스트 JSON 공백을 줄이고 근거의 `embedding`을 제외한다. `section_original`이 `section`과 동일할 때만 중복 필드를 제외한다. 다른 원문 제목은 보존한다.
- full: 기존 상세 결과를 들여쓰기한 JSON으로 제공한다. HTTP 단계별 진단도 포함한다.
- compact에서도 status, 근거 전체 원문과 URL, ID, 제목, 수집일, 적용 범위, 순위 및 점수, 최신성 경고, 답변 지침, 최종 답변과 인용을 보존한다. 문단을 요약하거나 자르지 않는다.
- 모델 호출 수, 공유 작업, 캐시 경로, 단계별 시간, 완료 계측 여부, 서버 버전 및 observation_id는 두 모드 모두 유지한다. compact에서는 `http_elapsed_ms`, `http_connections`, `http_bytes`, `http_timing_scope`만 생략하며 full이나 서버 원시 계측에서 확인할 수 있다.
- `metrics.response_detail`은 `compact-v1` 또는 `full-v1`이다. 이전 도구 스키마를 유지한 클라이언트도 생략 시 기본 compact 결과를 받는다.

텍스트 전용 클라이언트를 위해 `content[].text`에도 `structuredContent`와 같은 JSON을 제공한다. MCP 권장 호환 형식을 유지하며 한쪽만 근거를 받는 문제를 피한다. 전송 바이트 감소가 클라이언트 LLM 입력 토큰이나 전체 최종 답변 시간의 같은 비율 감소를 뜻하지 않는다. 서버의 기존 `server_elapsed_ms`는 도구 처리 기준이며, 후단 표현 변환 및 네트워크 왕복은 외부 벤치마크에서 별도로 측정한다.

캐시에 저장된 내부 결과를 수정하지 않으므로 compact 요청이 이후 full 요청의 진단 필드를 지우지 않는다. 출력 모드를 바꿔도 검색 캐시를 새로 만들지 않는다. 오류 및 타임아웃을 성공으로 바꾸지 않는다.

HTTP에서는 클라이언트가 gzip을 허용할 때 1KiB 이상 응답을 gzip level 4로 압축한다. `Accept-Encoding: identity` 클라이언트는 기존처럼 JSON을 받는다. Starlette의 SSE 제외 정책을 사용하므로 `text/event-stream`은 압축하지 않는다. 인증, Origin 검증, 요청 제한을 우회하지 않는다. 필요하면 `SERVING_HTTP_GZIP=false`로 HTTP 압축만 비활성화할 수 있다. stdio에는 HTTP 압축이 적용되지 않는다.
