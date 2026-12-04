"""학교 홈페이지 공개 게시판(학사공지, 장학금공지)의 글을 수집해 추출 결과로 저장한다 (2026-12-04).

  uv run python src/crawl_boards.py

- 대상: sources.yaml의 boards. 포털 게시판을 로그인 없이 보여 주는 www.korea.ac.kr 공개 페이지 (robots 허용)
- 목록: POST /portalBoard/ko/{fnct_no}/portalBoardList.do (쪽 넘김이 폼 전송). layout 값은 게시판 페이지의 폼에서 읽음
- 본문: GET /portalBoard/ko/{fnct_no}/{articleId}/portalBoardView.do
- 고르는 기준: 등록일이 since 이후(since가 없으면 전체), include_prefixes가 있으면 말머리([국가근로] 등)에 그중 하나가 들어간 글만
- 저장: data/raw/html/boards/{doc_id}.html(원문), data/extracted/{doc_id}.json(블록). 이후 clean.py → chunk.py가 그대로 처리
- doc_id = {board key}_{slug}(sources.yaml에 글마다 정한 이름, 예: scholarship_notice_262R_미래로장학금_재심),
  slug가 없으면 글 번호 끝자리(예: scholarship_notice_3899). 청크 section = 항목 제목 또는 정해 둔 짧은 이름
  → chunk_id 예: scholarship_notice_262R_미래로장학금_재심#선발 기준 (2026-12-04 결정)
- 등록일(posted_date)·작성 팀은 추출·정제 결과의 메타데이터에만 두고 청크(칸·본문)로는 넘기지 않음 (2026-12-04)
- 정제: 작성자 실명은 지우고 팀만 남김("김정현(학생지원팀)" → "학생지원팀"). 취소선(<s>)으로 지운 지난 내용은 뺌
- 첨부는 포털 주소(portal.korea.ac.kr/ctt/, robots 금지·로그인)로 연결돼 받지 않고 파일 이름만 본문 끝에 남김
- 게시판에서 사라진 글(기간 안)은 추출·정제 결과도 지움 → 변경 감지에서 "삭제"로 잡힘
"""
import re
import sys
from datetime import date
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

from common import DATA, REPORTS, Fetcher, load_sources, now_iso, today, write_json
from extract import HtmlExtractor, drop_button_links, render_md

BASE = "https://www.korea.ac.kr"
RAW_BOARDS = DATA / "raw" / "html" / "boards"
EXTRACTED = DATA / "extracted"
CLEAN = DATA / "clean"
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
ARTICLE_ID = re.compile(r"jf_view\('(\d+)'")
PREFIX = re.compile(r"^\s*\[([^\]]+)\]")
PERSON_TEAM = re.compile(r"^[가-힣]{2,4}\s*\((.+)\)$")      # 김정현(학생지원팀) → 학생지원팀


def board_layout(fetcher: Fetcher, page_url: str) -> str:
    form = BeautifulSoup(fetcher.get(page_url).content, "lxml").select_one("input[name=layout]")
    return form["value"] if form else ""


def list_articles(fetcher: Fetcher, board: dict) -> list[dict]:
    """게시판 전체 목록 (번호 순서와 등록일 순서가 다를 수 있어 끝까지 넘김)."""
    layout = board_layout(fetcher, urljoin(BASE, board["page"]))
    url = f"{BASE}/portalBoard/ko/{board['fnct_no']}/portalBoardList.do"
    out, seen = [], set()
    for page in range(1, 100):
        res = fetcher.post(url, data={"siteId": "ko", "layout": layout, "findType": "subject", "findWord": "",
                                      "startDate": "", "endDate": "", "page": str(page)})
        res.raise_for_status()
        rows = BeautifulSoup(res.content, "lxml").select("table tbody tr")
        new = 0
        for tr in rows:
            a = tr.select_one("a[onclick]")
            m = ARTICLE_ID.search(a.get("onclick", "")) if a else None
            d = DATE.search(tr.get_text(" ", strip=True))
            if not m or not d or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            out.append({"article_id": m.group(1), "title": a.get_text(" ", strip=True), "posted": d.group(0)})
            new += 1
        if new == 0:                       # 빈 쪽이거나 마지막 쪽을 다시 줄 때
            break
    return out


def wanted(article: dict, board: dict, since: date | None) -> bool:
    if int(article["article_id"][-8:]) in set(board.get("exclude_articles") or []):
        return False
    if since and date.fromisoformat(article["posted"]) < since:
        return False
    prefixes = board.get("include_prefixes")
    if not prefixes:
        return True
    m = PREFIX.match(article["title"])
    tokens = re.split(r"[/\-·,\s]+", m.group(1)) if m else []      # [기금/교외] → 기금, 교외
    return any(t in prefixes for t in tokens)


ITEM = re.compile(r"^\s*(\d{1,2})\.\s*(.+)$")            # 번호 항목 "4. 신청기간", "2. 신청기간: 11월 16일 …"


def split_numbered(blocks: list[dict], head: str, rule: dict) -> list[dict]:
    """글을 번호 항목(1. 2. …)마다 섹션으로 나눈다 (sources.yaml boards[].articles, 2026-12-04).
    섹션 이름 = 번호를 뗀 제목(":" 앞까지). 항목 줄 자체는 본문에 남긴다.
    첫 항목 앞의 소개 문단은 첫 섹션에 붙이고, 마지막 항목 뒤(날짜·서명·첨부)는 마지막 섹션에 붙는다.
    keep이 있으면 그 제목의 항목만 남기고 섹션 이름을 바꾼다."""
    title_line = blocks[0]["text"] if blocks and blocks[0]["type"] == "paragraph" else None
    intro, sections, current = [], [], None
    for b in blocks:
        lines = b["text"].splitlines() if b["type"] == "paragraph" else None
        if lines is None:
            (current["blocks"] if current else intro).append(b)
            continue
        for line in lines:
            m = ITEM.match(line)
            if m:
                current = {"title": re.split(r"\s*:\s*", m.group(2), maxsplit=1)[0].strip(), "blocks": []}
                sections.append(current)
            target = current["blocks"] if current else intro
            if not current and line == title_line:         # 글 제목을 되풀이한 첫 줄은 뺌
                continue
            target.append({"type": "paragraph", "text": line, "extraction_method": "html"})
    if sections:
        sections[0]["blocks"] = intro + sections[0]["blocks"]
    keep = rule.get("keep")
    out = []
    for sec in sections:
        name = sec["title"]
        if keep is not None:                               # 목록이면 그 항목만, {원래: 새 이름}이면 이름도 바꿈
            if name not in keep:
                continue
            name = keep[name] if isinstance(keep, dict) else name
        out += [b | {"section_path": [name]} for b in sec["blocks"]]
    return out


def parse_view(html: bytes, url: str, rule: dict | None = None) -> tuple[dict, list[dict]]:
    soup = BeautifulSoup(html, "lxml")
    view = soup.select_one(".board-view")
    title = view.select_one(".title strong").get_text(" ", strip=True)
    detail = {li.select_one("span").get_text(strip=True): li.get_text(" ", strip=True)
              .replace(li.select_one("span").get_text(strip=True), "", 1).strip()
              for li in view.select(".title .detail li") if li.select_one("span")}
    writer = detail.get("작성자", "")
    m = PERSON_TEAM.match(writer)
    team = m.group(1) if m else writer                  # 실명은 버리고 팀만
    body = view.select_one(".txt")
    for s in body.select("s, strike, del"):             # 취소선으로 지운 지난 내용
        if rule and rule.get("keep_strikethrough"):     # 남기라고 한 글은 취소선 표시(~~ ~~)를 붙여 남김
            s.replace_with(f"~~{s.get_text(' ', strip=True)}~~")
        else:
            s.decompose()
    drop_button_links(soup)
    ex = HtmlExtractor(url)
    ex.walk(body)
    ex.flush()
    head = f"등록일: {detail.get('등록일자', '')}" + (f" / 작성: {team}" if team else "")
    blocks = list(ex.blocks)               # 등록일·작성 팀 줄은 넣지 않음 (2026-12-04 사용자 요청, 메타데이터에만 보관)
    files = [a.get_text(" ", strip=True) for a in view.select(".attachment a")]
    if files:
        blocks.append({"section_path": [], "type": "list", "items": [f"- 첨부: {f}" for f in files],
                       "extraction_method": "html"})
    if rule and rule.get("split") == "numbered":
        blocks = split_numbered(blocks, head, rule)
    return {"title": title, "posted": detail.get("등록일자"), "team": team, "attachments": files}, blocks


def main():
    cfg = load_sources()
    boards = cfg.get("boards", [])
    robots = RobotFileParser(BASE + "/robots.txt")
    robots.read()
    fetcher = Fetcher()
    ua = fetcher.session.headers["User-Agent"]
    report = {"run_at": now_iso(), "boards": {}}
    RAW_BOARDS.mkdir(parents=True, exist_ok=True)

    for board in boards:
        since = date.fromisoformat(str(board["since"])) if board.get("since") else None   # 없으면 전체
        articles = list_articles(fetcher, board)
        picked = [a for a in articles if wanted(a, board, since)]
        keep = set()
        for a in picked:
            number = int(a["article_id"][-8:])                    # 글 번호 000100000000003899 → 3899
            rule = (board.get("articles") or {}).get(number) or {}   # 글별 규칙
            doc_id = f"{board['key']}_{rule.get('slug') or number}"  # 이름을 정해 둔 글은 이름, 아니면 번호
            url = f"{BASE}/portalBoard/ko/{board['fnct_no']}/{a['article_id']}/portalBoardView.do"
            if not robots.can_fetch(ua, url):
                print(f"[robots 금지] {url}")
                continue
            res = fetcher.get(url)
            res.raise_for_status()
            (RAW_BOARDS / f"{doc_id}.html").write_bytes(res.content)
            meta, blocks = parse_view(res.content, url, rule)
            doc = {"doc_id": doc_id, "source_type": "html", "doc_title": f"{board['name']} > {meta['title']}",
                   "url": url, "attachment_url": None, "scope": board.get("scope", "공통"),
                   "category": board["name"], "collected_at": today(), "posted_date": meta["posted"],
                   # 나누지 않는 글의 청크 section: 정해 둔 이름, 없으면 말머리 뗀 제목
                   "section_title": rule.get("section") or PREFIX.sub("", meta["title"]).strip() or meta["title"],
                   "attachments": meta["attachments"], "blocks": blocks}
            write_json(EXTRACTED / f"{doc_id}.json", doc)
            (EXTRACTED / f"{doc_id}.md").write_text(render_md(doc), encoding="utf-8")
            if doc_id in keep:
                raise SystemExit(f"doc_id 중복: {doc_id} (sources.yaml boards[].articles의 slug 확인)")
            keep.add(doc_id)
        removed = []
        for path in EXTRACTED.glob(f"{board['key']}_*.json"):     # 게시판에서 사라진 글
            if path.stem not in keep:
                removed.append(path.stem)
                for d in (EXTRACTED, CLEAN):
                    for ext in (".json", ".md"):
                        (d / f"{path.stem}{ext}").unlink(missing_ok=True)
        report["boards"][board["key"]] = {"listed": len(articles), "picked": len(picked), "saved": len(keep),
                                         "removed": removed, "titles": [a["title"] for a in picked]}
        print(f"{board['name']}: 목록 {len(articles)}개 중 {len(picked)}개 수집 ({'since ' + str(since) if since else '전체'}"
              f"{', 말머리 ' + '·'.join(board['include_prefixes']) if board.get('include_prefixes') else ''})"
              f"{f', 삭제 {len(removed)}개' if removed else ''}")
    write_json(REPORTS / f"boards_{today()}.json", report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
