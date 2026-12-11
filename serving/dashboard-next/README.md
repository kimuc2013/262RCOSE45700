# KU MCP Operations: Next.js 정적 대시보드

Next.js 16 App Router와 ARC의 실제 공개 컴포넌트로 구현한 모니터링 화면이다. 화면은 정적 export이고, 지표와 요청 기록은 기존 Python owner API에서 실행 중 조회한다. Node.js 서버, SSR, Server Actions는 운영에서 필요하지 않다.

## 빌드

Node.js 22 이상에서 이 디렉터리를 기준으로 실행한다.

```sh
npm ci
npm run build
npm test
```

`out/`에 정적 사이트가 생성된다. 빌드 후 `scripts/package.mjs`가 같은 파일을 Python 패키지의 `../src/academic_mcp/dashboard_assets/next/`로 복사하고 소스 해시를 `build.json`에 기록한다. 실제 지표, 원문, API 주소의 인증정보 및 관리자 키는 빌드에 넣지 않는다. API의 실시간 응답을 빌드 때 가져오지 않는다.

`basePath`는 `/ops`다. 정적 파일은 `/ops/`에, 자산은 `/ops/_next/*`에 매핑해야 한다. `out/`을 웹 루트에 그냥 올리는 구성은 자산 경로가 맞지 않는다. 정적 호스트를 별도로 쓸 때도 `/ops/api/metrics`, `/ops/api/requests`, `/ops/api/stream`을 인증된 기존 백엔드로 프록시해야 하며, 임의 외부 API URL을 브라우저에 지정하는 기능은 없다.

## 로컬에서 실제 운영 지표 보기

프로젝트 루트의 기존 비공개 설정을 쓰는 실행기:

```sh
serving/.venv/bin/python deployments/live-dashboard-20261120/serve.py --port 18815
```

`http://127.0.0.1:18815/ops/`에서 빌드한 Next.js 화면과 실제 운영 지표가 연결된다. Python 브리지의 관리자 키는 브라우저에 전달되지 않는다. Host/Origin 검증과 필터 허용 목록, 동시 조회 제한은 유지한다. 포트와 환경변수를 직접 설정할 때는 기존 `academic-dashboard` 실행 계약을 따른다.

`npm run dev`는 별도 UI 개발 서버다. 운영 데이터까지 연결된 검증은 위 정적 빌드 + Python 브리지로 한다.

## 기능과 범위

- React 상태 기반 기간/1,5,15분 집계/트래픽 선택, SSE 실시간 수신, 정지/재개/수동 갱신. 갱신 요청은 중첩하지 않고 조건 변경 시 이전 요청을 취소한다.
- 실제 표본 수, 모델 무호출 응답률, 캐시, 지연, 모델 API 시도 및 토큰 지표. 지표 정의는 기존 서버와 같다.
- 요청 목록 검색/도구/결과/캐시 필터, 커서 페이지 이동, 실시간 복귀, 목록 옆의 인라인 상세 입력/서버 응답/지표.
- ARC CodeBlock 기반 줄 번호/구문 강조 JSON과 Copy. 요청 문서는 코드로 실행하지 않고 데이터로만 표시한다.
- 밝은/어두운 테마, 키보드 포커스 및 축소된 모션 선호 지원.
- 차트는 앞서 요청한 shadcn Chart + Recharts를 유지했다. 비율과 p50/p95는 연결 없는 점, 요청/실패는 누적 막대, 빈 구간은 null이다. 서버 밖 LLM의 사용량이나 정답률은 추정하지 않는다.

ARC foundation, Button, Badge, Input, Select, Tabs, Dialog, CopyButton, JsonViewer, CodeBlock은 공식 무료 레지스트리 소스다. `ARC_SOURCES.json`에 URL 및 원본 해시, `LICENSE-ARC.txt`에 MIT 고지를 보존했다. 토큰의 상대 import 연결 파일까지 ARC 레지스트리 원본을 그대로 보존했다. Webhooks Pro 소스를 포함하지 않았으며 공개 미리보기를 분석해 로그 영역을 독립 구현했다. 넓은 컨테이너에서는 목록과 인스펙터를 좌우에, 880px 미만에서는 위아래로 배치한다. 선택 행 강조와 위/아래/Home/End 키 선택을 제공하며 모달은 사용하지 않는다. shadcn MIT 고지는 `SHADCN_LICENSE.md`, 나머지 의존성 고지는 배포 JS의 LICENSE 파일에 포함된다.

## 운영 통합

Python의 `/ops`, `/ops/`는 패키징된 정적 index를 제공한다. `/ops/_next/*`는 포함된 자산만 제공하고 경로 탈출/심볼릭 링크로 외부 파일을 읽는 것을 거부한다. Caddy에서 정적 자산은 공개하고 owner API는 기존 owner 키만 허용한다. 로컬 브리지의 `/api/*` 이전 주소도 호환한다.

Next 빌드가 누락되면 `dashboard_not_built`(503)로 알린다. 이전 HTML 셸과 esbuild 프로젝트는 제거했다. CI는 Next 빌드 및 export 검증을 수행한다. 기존 HTML을 iframe이나 innerHTML로 끼워 넣는 구현은 없다.

## 실시간 관측

`GET /ops/api/stream?hours=1&bucket_minutes=5&traffic=all`은 owner 전용 SSE다. 정적 브라우저는 Authorization 헤더를 지원하는 fetch 스트림을 사용하며, 로컬 브리지는 키를 서버 메모리에만 둔다. 지표 DB 커밋 알림을 받아 지표와 최근 50개 요청의 최신 스냅샷을 전송한다. 기본 화면에는 주기적인 REST 폴링이 없다. 상세와 검색/필터/이전 페이지는 REST로 읽으며, 실시간 필터 목록은 스트림 갱신 알림에 맞춰 재조회한다.

1초 단위로 갱신을 합치며, 무요청 구간에는 15초 간격으로 시간 창을 갱신한다. 기록은 기존 SQLite 보관 정책을 따른다. 느린 연결은 중간 스냅샷을 생략할 수 있으며 개별 이벤트의 무손실 전송을 보장하지 않는다. 재접속은 Last-Event-ID와 함께 현재 스냅샷을 다시 받아 복구한다. 60초마다 인증 갱신을 위해 연결을 교체한다. 서버 재시작과 네트워크 단절에는 최대 15초 지수 백오프로 재연결하며 UI에 상태를 표시한다.

서버 프로세스당 스트림 32개, 로컬 브리지 4개, 최대 프레임 2MiB, 소켓 전송 대기 10초 제한이다. DB 커밋 알림은 같은 프로세스 내에서 동작하며 별도 프로세스가 쓰는 DB 변경은 15초 갱신에서 반영된다. 현재 단일 서빙 프로세스에 맞춘 구조다. Caddy는 스트림 프록시 버퍼링을 끈다. Grafana/Loki 제품을 설치하는 구성은 아니다.
