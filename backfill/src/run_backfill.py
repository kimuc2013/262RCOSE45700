"""백필 파이프라인을 한 번에 실행하고, 바뀐 것이 있으면 S3에 올린다 (재수집 자동화).

  uv run python src/run_backfill.py --mode calendar            # 학사일정 + 공지 게시판 (매주)
  uv run python src/run_backfill.py --mode full                # 전체 (학기마다)
  uv run python src/run_backfill.py --mode full --upload       # 바뀐 것이 있으면 S3 업로드

- 단계 스크립트를 순서대로 실행하고, 하나라도 실패하면 거기서 멈춘다 (업로드 안 함).
  예: 페이지 하나를 못 받았는데 계속 진행하면 그 문서의 청크가 "삭제"로 잡히므로 멈추는 것이 안전하다.
- 업로드는 changes.json에 추가·변경·삭제가 있을 때만 한다 (--force-upload로 강제).
- changes.json의 비교 기준은 "마지막으로 S3에 올린 버전"이다. 변경 감지는 기준을 그대로 둔 채 비교하고,
  업로드에 성공한 뒤에만 기준을 갱신한다 (업로드 없이 시험 실행해도 변경이 사라지지 않음).
- 청크가 한 번에 많이 삭제되면(기본 20% 초과) 사이트 장애로 보고 업로드하지 않는다.
- S3 경로: s3://{BACKFILL_S3_BUCKET}/{BACKFILL_S3_PREFIX}/{dataset_version}/
  데이터 파일 → manifest.json 순서로 올리고, 마지막에 {prefix}/latest.json을 갱신한다.
  latest.json을 따라가면 항상 다 올라간 버전만 보인다.
- 버킷 이름은 공개 저장소에 쓰지 않으므로 환경 변수로만 받는다.
- 로그에는 개수와 시간만 남긴다 (청크 내용은 출력하지 않음). 실행 기록: data/reports/run_{날짜}_{mode}.json
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from common import DATA, REPORTS, now_iso, read_json, today, write_json

BACKFILL = Path(__file__).resolve().parent.parent
EXPORT = DATA / "export"

# 변경 감지는 --keep-baseline으로 비교만 하고, S3 업로드에 성공한 뒤에만 기준을 갱신한다.
# 그래야 업로드 없이 시험 실행하거나 업로드가 막혀도, 다음 실행의 changes.json이 "마지막으로 전달한 버전" 기준이 된다.
STAGES = {
    "calendar": [
        ["crawl.py", "--only", "calendar"],
        ["parse_calendar.py"],
        ["crawl_boards.py"],       # 학사공지·장학금공지 새 글 (최신 공지는 매주 갱신)
        ["clean.py"],
        ["chunk.py"],              # export/calendar.jsonl 사본과 manifest 갱신
        ["detect_changes.py", "--keep-baseline"],
    ],
    "full": [
        ["crawl.py"],
        ["parse_calendar.py"],
        ["fetch_attachments.py"],
        ["extract.py"],
        ["crawl_boards.py"],
        ["clean.py"],
        ["parse_manual.py"],       # 직접 받아 둔 공식 문서 (sources.yaml의 manual_docs)
        ["chunk.py"],
        ["detect_changes.py", "--keep-baseline"],
    ],
}
COMMIT_BASELINE = ["detect_changes.py"]
UPLOAD_FILES = ["chunks.jsonl", "calendar.jsonl", "changes.json", "manifest.json"]   # manifest는 데이터 파일 다음


def run_stages(commands: list[list[str]]) -> list[dict]:
    env = os.environ | {"PYTHONIOENCODING": "utf-8"}
    results = []
    for cmd in commands:
        name = cmd[0].removesuffix(".py")
        print(f"\n▶ {name}", flush=True)
        start = time.monotonic()
        code = subprocess.run([sys.executable, str(BACKFILL / "src" / cmd[0]), *cmd[1:]],
                              cwd=BACKFILL, env=env).returncode
        results.append({"stage": name, "returncode": code, "seconds": round(time.monotonic() - start, 1)})
        print(f"  {name}: {'성공' if code == 0 else f'실패 (종료 코드 {code})'}, {results[-1]['seconds']}초", flush=True)
        if code != 0:
            break
    return results


def change_counts(changes: dict) -> dict:
    """changes.json의 ID 목록 → 개수."""
    def count(v):
        return len(v) if isinstance(v, list) else (v or 0)
    return {kind: {k: count(changes.get(kind, {}).get(k)) for k in ("added", "modified", "removed", "unchanged")}
            for kind in ("docs", "chunks", "events")}


def upload(dataset_version: str) -> str:
    import boto3                   # 업로드할 때만 필요

    bucket = os.getenv("BACKFILL_S3_BUCKET")
    if not bucket:
        raise SystemExit("BACKFILL_S3_BUCKET이 비어 있음 (.env 또는 실행 환경 변수에 설정)")
    prefix = os.getenv("BACKFILL_S3_PREFIX", "backfill").strip("/")
    s3 = boto3.client("s3")
    base = f"{prefix}/{dataset_version}"
    for name in UPLOAD_FILES:
        s3.upload_file(str(EXPORT / name), bucket, f"{base}/{name}")
        print(f"  업로드: {name}", flush=True)
    latest = {"dataset_version": dataset_version, "path": f"{base}/", "uploaded_at": now_iso()}
    write_json(EXPORT / "latest.json", latest)
    s3.upload_file(str(EXPORT / "latest.json"), bucket, f"{prefix}/latest.json")
    print(f"  latest.json → {base}/", flush=True)
    return f"{base}/"


def main():
    ap = argparse.ArgumentParser(description="백필 파이프라인 일괄 실행")
    ap.add_argument("--mode", choices=list(STAGES), required=True)
    ap.add_argument("--upload", action="store_true", help="바뀐 것이 있으면 S3에 올림")
    ap.add_argument("--force-upload", action="store_true", help="바뀐 것이 없어도 올림")
    ap.add_argument("--max-removed-ratio", type=float, default=0.2,
                    help="삭제된 청크 비율이 이보다 크면 업로드하지 않음 (사이트 장애 방지)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")       # Windows 콘솔에서도 한글이 깨지지 않게

    started = time.monotonic()
    report = {"run_at": now_iso(), "mode": args.mode}
    report["stages"] = run_stages(STAGES[args.mode])
    ok = all(s["returncode"] == 0 for s in report["stages"]) and len(report["stages"]) == len(STAGES[args.mode])

    if ok:
        counts = change_counts(read_json(EXPORT / "changes.json", {}))
        manifest = read_json(EXPORT / "manifest.json", {})
        report |= {"dataset_version": manifest.get("dataset_version"), "changes": counts}
        changed = any(counts[k][c] for k in counts for c in ("added", "modified", "removed"))
        ch = counts["chunks"]
        before = ch["modified"] + ch["removed"] + ch["unchanged"]
        removed_ratio = ch["removed"] / before if before else 0.0
        print(f"\n변경: 청크 +{ch['added']} ~{ch['modified']} -{ch['removed']}, "
              f"학사일정 +{counts['events']['added']} ~{counts['events']['modified']} -{counts['events']['removed']}")

        if not (args.upload or args.force_upload):
            report["upload"] = "skipped: --upload 없음"
        elif removed_ratio > args.max_removed_ratio:
            report["upload"] = f"blocked: 청크 {removed_ratio:.0%} 삭제 (기준 {args.max_removed_ratio:.0%})"
            ok = False
        elif not changed and not args.force_upload:
            report["upload"] = "skipped: 바뀐 것 없음"
        else:
            try:
                report["upload"] = upload(report["dataset_version"])
            except Exception as e:                         # 인증·네트워크 오류: 기준은 그대로 두고 실패로 기록
                report["upload"] = f"failed: {type(e).__name__}: {e}"
                ok = False
            else:
                commit = run_stages([COMMIT_BASELINE])     # 올린 버전을 다음 비교 기준으로
                report["stages"] += commit
                ok = commit[0]["returncode"] == 0
        print(f"업로드: {report['upload']}")

    report["seconds"] = round(time.monotonic() - started, 1)
    report["ok"] = ok
    write_json(REPORTS / f"run_{today()}_{args.mode}.json", report)
    print(f"\n{'완료' if ok else '실패'}: {report['seconds']}초 → data/reports/run_{today()}_{args.mode}.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
