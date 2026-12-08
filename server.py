import os
import sys
import xml.etree.ElementTree as ET

import httpx
from bs4 import BeautifulSoup
from mcp.server.mcpserver import MCPServer

BASE = "https://www.konkuk.ac.kr"

BOARDS = {
    "학사": ("konkuk", 234),
    "장학": ("konkuk", 235),
    "일반": ("konkuk", 238),
}

HEADERS = {"User-Agent": "Mozilla/5.0 (personal MCP connector)"}

mcp = MCPServer(
    name="konkuk",
    instructions="건국대학교 홈페이지의 공개 공지사항(학사, 장학, 일반)을 조회합니다.",
)


def _fetch(url):
    r = httpx.get(url, headers=HEADERS, timeout=15, follow_redirects=True)
    r.raise_for_status()
    return r.text


def parse_rss(xml_text):
    root = ET.fromstring(xml_text.strip())
    items = []
    for it in root.iter("item"):
        def get(tag):
            el = it.find(tag)
            return (el.text or "").strip() if el is not None else ""
        link = get("link")
        if link.startswith("/"):
            link = BASE + link
        items.append({
            "title": get("title"),
            "date": get("pubDate")[:10],
            "author": get("author"),
            "url": link.replace("?layout=unknown", ""),
        })
    return items


@mcp.tool()
def list_boards() -> list[str]:
    """조회할 수 있는 게시판 이름 목록을 돌려줍니다."""
    return list(BOARDS.keys())


@mcp.tool()
def get_notices(board: str = "학사", limit: int = 10, keyword: str = "") -> list[dict]:
    """건국대 게시판(학사/장학/일반)의 최근 공지를 가져옵니다. keyword를 넣으면 제목으로 거릅니다."""
    if board not in BOARDS:
        raise ValueError(f"없는 게시판이에요. 가능한 값: {list(BOARDS)}")
    site, board_id = BOARDS[board]
    limit = max(1, min(limit, 50))
    items = parse_rss(_fetch(f"{BASE}/bbs/{site}/{board_id}/rssList.do?row=50"))
    if keyword:
        items = [i for i in items if keyword in i["title"]]
    return items[:limit]


@mcp.tool()
def get_notice_detail(url: str) -> str:
    """공지 글 하나의 본문과 첨부파일 이름을 가져옵니다."""
    if not url.startswith(BASE + "/bbs/"):
        raise ValueError("건국대 홈페이지 게시글 주소만 열 수 있어요.")
    soup = BeautifulSoup(_fetch(url), "html.parser")
    body = soup.select_one(".view-con")
    text = body.get_text("\n", strip=True) if body else ""
    if not text:
        text = "(본문이 이미지로만 되어 있어 글자를 읽을 수 없어요. 원문 링크를 확인하세요.)"
    files = [a.get_text(strip=True) for a in soup.select('a[href*="download"]')]
    if files:
        text += "\n\n[첨부파일] " + ", ".join(files)
    return text[:8000]


def self_test():
    print("게시판:", list_boards())
    for board in BOARDS:
        print(f"\n[{board}] 최근 공지 3개")
        notices = get_notices(board, limit=3)
        for n in notices:
            print(f" - {n['date']} | {n['title']}")
        if notices:
            print("   본문:", get_notice_detail(notices[0]["url"])[:150].replace("\n", " "))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        self_test()
    else:
        port = int(os.environ.get("PORT", "8000"))
        mcp.run(transport="streamable-http", host="0.0.0.0", port=port, stateless_http=True)