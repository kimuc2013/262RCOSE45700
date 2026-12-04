# 데이터 백필

고려대 교육정보 사이트의 학부 공통 학사정보를 수집해 청크·학사일정 파일로 만드는 파이프라인.

## 실행 준비

Python 3.12 이상과 uv를 사용한다 (서빙과 같은 환경). 의존성 버전은 `uv.lock`에 고정되어 있다.

```bash
cd backfill
uv sync --frozen                 # backfill/.venv 생성
cp .env.example .env             # 값 채우기
```

`backfill/.env`는 커밋하지 않는다. 엔드포인트 주소는 공개 저장소에 올리지 않으므로 팀 채널의 Furiosa RAG API 가이드에서 확인한다.

| 변수 | 필수 | 기본값 | 설명 |
|---|---|---|---|
| `BGE_BASE_URL` | 임베딩 단계 | 없음 | 임베딩 API 주소 (`http://<host>:<port>/v1`) |
| `BGE_MODEL` | | `furiosa-ai/bge-m3` | 임베딩 모델 |
| `BGE_REVISION` | | `v2026.4` | 모델 revision (manifest.json에 기록) |
| `EMBED_BATCH_SIZE` | | `32` | 한 요청에 묶어 보낼 문장 수. 세 조가 함께 쓰는 서버라 배치로 보냄 |
| `QWEN_BASE_URL` | VLM 사용 시 | 없음 | 이미지를 읽을 멀티모달 모델 API 주소 (`sources.yaml`의 `vlm_images`만 읽음) |
| `QWEN_VLM_MODEL` | | `furiosa-ai/Qwen3-VL-32B-Instruct` | 멀티모달 모델 (`furiosa-ai/` 포함해야 함) |
| `FURIOSA_API_KEY` | VLM 사용 시 | 없음 | Qwen API 키 |
| `DATA_DIR` | | `data` | 데이터 폴더 (`backfill/` 기준) |
| `USER_AGENT` | | `KU-AcademicInfo-MCP-Backfill/0.1 (student project)` | 크롤러 User-Agent |
| `REQUEST_INTERVAL_SEC` | | `1.0` | 요청 사이 간격(초) |
| `BACKFILL_S3_BUCKET` | 업로드 시 | 없음 | 결과를 올릴 S3 버킷 (공개 저장소에 쓰지 않음) |
| `BACKFILL_S3_PREFIX` | | `backfill` | S3 안의 폴더 |

필수 변수가 비어 있으면 해당 단계가 빠진 변수 이름을 알려주고 멈춘다.

## 한 번에 실행 (재수집)

```bash
uv run python src/run_backfill.py --mode calendar           # 학사일정 + 공지 게시판 (매주, 1분 안쪽)
uv run python src/run_backfill.py --mode full               # 전체 (학기마다)
uv run python src/run_backfill.py --mode full --upload      # 바뀐 것이 있으면 S3에 올림
```

- 아래 단계를 순서대로 실행하고, 하나라도 실패하면 멈춘다 (업로드 안 함).
- `--upload`: `changes.json`에 추가·변경·삭제가 있을 때만 `s3://{버킷}/{prefix}/{dataset_version}/`에 올리고, 마지막에 `{prefix}/latest.json`을 갱신한다. 바뀐 것이 없어도 올리려면 `--force-upload`.
- `changes.json`은 **마지막으로 S3에 올린 버전**과 비교한다. 업로드에 성공해야 비교 기준이 갱신되므로, 업로드 없이 시험 실행해도 변경이 사라지지 않는다.
- 청크가 한 번에 20% 넘게 삭제되면 사이트 장애로 보고 업로드하지 않는다 (`--max-removed-ratio`).
- 실행 기록(단계별 시간, 변경 개수, 업로드 여부): `data/reports/run_{날짜}_{mode}.json`. 로그에는 개수만 남고 청크 내용은 출력하지 않는다.

## 단계별 실행 (`backfill/`에서)

```bash
uv run python src/crawl.py              # 1단계 크롤링 (--only calendar | pages)
uv run python src/parse_calendar.py     # 학사일정 → data/calendar.jsonl
uv run python src/fetch_attachments.py  # 2단계 첨부 받기 (바뀌지 않은 파일은 다시 받지 않음)
uv run python src/extract.py            # 3단계 텍스트 추출 → data/extracted/{doc_id}.json, 미리보기 .md
uv run python src/crawl_boards.py       # 학교 홈페이지 공개 게시판(학사공지·장학금공지) 새 글 → data/extracted/
uv run python src/clean.py              # 4단계 정제 → data/clean/{doc_id}.json, 미리보기 .md
uv run python src/parse_manual.py       # 직접 받아 둔 공식 문서(sources.yaml의 manual_docs) → data/clean/
uv run python src/chunk.py             # 6단계 청킹 → data/export/chunks.jsonl, calendar.jsonl, manifest.json
uv run python src/detect_changes.py     # 5단계 변경 감지 → data/export/changes.json (--dry-run: 비교만)
```

재수집 순서: `crawl.py` → (`parse_calendar.py`) → `fetch_attachments.py` → `extract.py` → `crawl_boards.py` → `clean.py` → `parse_manual.py` → `chunk.py` → `detect_changes.py`.
`data/export/`의 파일은 원문 발췌가 들어 있어 공개 저장소에 올리지 않고 S3로 전달한다. 형식 예시는 `data/chunks.sample.jsonl`.
`changes.json`에는 지난 실행과 비교해 추가·변경·삭제된 문서(`doc_id`)와 학사일정 행사(`event_id`)가 들어간다. 수집일만 바뀐 것은 변경으로 보지 않는다.
문서는 64비트 SimHash 지문의 해밍 거리가 기준값(`config/sources.yaml`의 `change_detection.simhash_threshold`, 현재 0) 이하면 실질적 변경이 아닌 것으로 보고 건너뛴다(`skipped`). 학사일정은 행사별로 정확히 비교한다.

의존성을 바꿀 때는 `pyproject.toml`을 고친 뒤 `uv lock`으로 `uv.lock`을 갱신하고 둘 다 커밋한다.
