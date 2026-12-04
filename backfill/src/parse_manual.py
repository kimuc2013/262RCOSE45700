"""사람이 직접 받아 둔 공식 문서(크롤링 대상이 아닌 PDF 등)를 정리해 청크로 만들 수 있게 한다.

  uv run python src/parse_manual.py

- 대상: sources.yaml의 manual_docs (원본은 data/raw/manual/, 커밋 안 함)
- 출력: data/raw/manual/{doc_id}.parsed.json(읽은 표 그대로), data/clean/{doc_id}.json(청킹용 블록) + 미리보기 .md
  (data/extracted에는 쓰지 않음: clean.py가 그 폴더의 문서를 일반 추출 결과로 다시 정제하기 때문)
- 문서마다 parser를 지정한다. 지금은 scholarship_schedule(장학금 일정표) 하나.

scholarship_schedule (2026-12-04, "2026학년도 장학금 일정 안내(학부)" PDF)
- 표 하나가 연도·날짜 칸이 병합된 블록 19개로 나뉘어 있다. 블록 = 같은 날짜 칸을 공유하는 행들
- 연도는 왼쪽 병합 칸에 한 번만 있으므로, 블록의 시작 월이 이전보다 6개월 넘게 줄면(12월 → 1월) 다음 해로 본다
- 비고 칸도 여러 행에 걸쳐 병합되어 있어 행 단위로 정확히 나눌 수 없다 → 원문 블록 단위로 일정과 비고를 한 줄에 남긴다
- 장학금 종류별로 섹션을 나눈다 (질문이 "미래로장학금 신청 언제야?"처럼 종류로 들어오므로).
  한 블록에 여러 종류가 있으면 해당하는 종류 섹션마다 그 블록 줄을 넣는다
- 일정 이름은 원문 그대로 둔다. 원문에서 2026년 12월~2027년 2월 행이 "2026-1R"로 적혀 있는데(2027-1R로 보임),
  날짜는 연도 계산으로 바로잡히고 이름은 고치지 않는다
"""
import re
import sys
from pathlib import Path

import pdfplumber

from common import DATA, load_sources, now_iso, today, write_json

BACKFILL = Path(__file__).resolve().parent.parent
EXTRACTED = DATA / "extracted"
CLEAN = DATA / "clean"

SCHOLARSHIP_TYPES = [            # (섹션 이름, 일정 이름에 들어 있으면 이 종류)
    ("미래로장학금", "미래로장학금"),
    ("국가장학금", "국가장학금"),
    ("교내장학금", "교내장학금"),
    ("학생처특별장학금", "학생처특별장학금"),
    ("교외장학금", "교외장학재단"),
]


def cell_text(value) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def scholarship_schedule(pdf_path: Path) -> tuple[list[dict], list[dict]]:
    """→ (읽은 블록 목록, 청킹용 블록 목록)."""
    with pdfplumber.open(pdf_path) as pdf:
        tables = [t.extract() for t in pdf.pages[0].find_tables()]
    groups, year, last_month = [], None, None
    for rows in tables:
        if any(cell_text(c) == "년" for r in rows for c in r):          # 머리글·범례 블록
            continue
        width = max(len(r) for r in rows)
        if width == 4:      # 월 | 일 | 일정 | 비고 (첫 행 시작일, 마지막 행 종료일, 가운데 "~")
            start, end = rows[0], rows[-1]
            month = int(cell_text(start[0]))
            when = (int(cell_text(start[0])), int(cell_text(start[1])), int(cell_text(end[0])), int(cell_text(end[1])))
            names = [cell_text(r[2]) for r in rows if cell_text(r[2])]
            notes = [cell_text(r[3]) for r in rows if cell_text(r[3])]
        else:               # 날짜(예: "2월 예정") | 일정 | 비고
            label = next(cell_text(r[0]) for r in rows if cell_text(r[0]))
            month = int(re.match(r"(\d+)", label).group(1))
            when = label
            names = [cell_text(r[1]) for r in rows if cell_text(r[1])]
            notes = [cell_text(r[2]) for r in rows if cell_text(r[2])]
        if year is None:
            year = 2026
        elif month < last_month - 6:                                     # 12월 → 1월: 다음 해
            year += 1
        last_month = month
        if isinstance(when, tuple):
            m1, d1, m2, d2 = when
            y2 = year + 1 if m2 < m1 else year
            date = f"{year}-{m1:02d}-{d1:02d} ~ {y2}-{m2:02d}-{d2:02d}"
        else:
            date = f"{year}년 {when.replace('27년', '2027년')}"
        groups.append({"date": date, "names": names, "notes": list(dict.fromkeys(notes))})

    blocks = []
    for section, keyword in SCHOLARSHIP_TYPES:
        items = []
        for g in groups:
            if any(keyword in n for n in g["names"]):
                line = f"- {g['date']}: {' / '.join(g['names'])}"
                if g["notes"]:
                    line += f" (비고: {', '.join(g['notes'])})"
                items.append(line)
        if items:
            blocks.append({"section_path": [section], "page": 1, "type": "list", "items": items,
                           "extraction_method": "pdf_text"})
    return groups, blocks


PARSERS = {"scholarship_schedule": scholarship_schedule}


def render_md(doc: dict) -> str:
    out = [f"# {doc['doc_title']}", "", f"- 원본: {doc['source_file']}", f"- URL: {doc['url']}", ""]
    for b in doc["blocks"]:
        out += [f"## {' > '.join(b['section_path'])}", *b["items"], ""]
    return "\n".join(out)


def main():
    docs = load_sources().get("manual_docs", [])
    for cfg in docs:
        path = BACKFILL / cfg["file"]
        groups, blocks = PARSERS[cfg["parser"]](path)
        base = {"doc_id": cfg["doc_id"], "doc_title": cfg["doc_title"], "url": cfg.get("url"),
                "attachment_url": cfg.get("attachment_url"), "scope": cfg.get("scope", "공통"),
                "category": cfg.get("category"), "collected_at": cfg.get("collected_at") or today(),
                "source_file": path.name, "parsed_at": now_iso()}
        write_json(path.parent / f"{cfg['doc_id']}.parsed.json", base | {"source_type": "pdf", "groups": groups})
        (EXTRACTED / f"{cfg['doc_id']}.json").unlink(missing_ok=True)     # 예전 버전이 남긴 파일 정리
        doc = base | {"source_type": "pdf_table", "blocks": blocks}
        write_json(CLEAN / f"{cfg['doc_id']}.json", doc)
        (CLEAN / f"{cfg['doc_id']}.md").write_text(render_md(doc), encoding="utf-8")
        print(f"{cfg['doc_id']}: 블록 {len(groups)}개 → 섹션 {len(blocks)}개 "
              f"({', '.join(b['section_path'][0] for b in blocks)})")
    if not docs:
        print("manual_docs 없음")
    return 0


if __name__ == "__main__":
    sys.exit(main())
