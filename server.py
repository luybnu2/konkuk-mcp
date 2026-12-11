"""
건국대 MCP 커넥터
- 1단계: 건국대 홈페이지 공개 공지사항 (학사/장학/일반)
- 2단계: 학사정보시스템 내 정보 조회 (졸업요건, 학기별 성적, 시간표) - 조회만 함

환경변수 (Render에서 설정)
  KUIS_ID, KUIS_PW : 학사정보시스템 아이디/비밀번호
  MCP_SECRET       : 접속 주소를 /mcp-<값> 으로 숨기는 비밀값
"""

import os
import sys
import xml.etree.ElementTree as ET

import httpx
from bs4 import BeautifulSoup
from mcp.server.mcpserver import MCPServer

BASE = "https://www.konkuk.ac.kr"

# 게시판: "이름": ("사이트", 게시판번호)
BOARDS: dict[str, tuple[str, int]] = {
    "학사": ("konkuk", 234),
    "장학": ("konkuk", 235),
    "일반": ("konkuk", 238),
}

# 학교 서버가 일반 브라우저가 아니면 로그인을 거부해서, 크롬 브라우저 정보를 씁니다.
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"}

mcp = MCPServer(
    name="konkuk",
    instructions="건국대학교 공지사항(공개)과, 사용자 본인의 학사정보시스템 정보(졸업요건, 성적, 시간표)를 조회만 합니다.",
)


def _fetch(url: str) -> str:
    r = httpx.get(url, headers=HEADERS, timeout=15, follow_redirects=True)
    r.raise_for_status()
    return r.text


def parse_rss(xml_text: str) -> list[dict]:
    """RSS 글자를 받아 공지 목록(제목, 날짜, 작성자, 링크)으로 바꿉니다."""
    root = ET.fromstring(xml_text.strip())
    items = []
    for it in root.iter("item"):
        def get(tag: str) -> str:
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
    """건국대 게시판의 최근 공지를 가져옵니다.

    board: list_boards()에 나오는 게시판 이름
    limit: 가져올 개수 (최대 50)
    keyword: 제목에 이 단어가 들어간 글만 (비워두면 전체)
    """
    if board not in BOARDS:
        raise ValueError(f"없는 게시판이에요. 가능한 값: {list(BOARDS)}")
    site, board_id = BOARDS[board]
    limit = max(1, min(limit, 50))
    xml_text = _fetch(f"{BASE}/bbs/{site}/{board_id}/rssList.do?row=50")
    items = parse_rss(xml_text)
    if keyword:
        items = [i for i in items if keyword in i["title"]]
    return items[:limit]


@mcp.tool()
def get_notice_detail(url: str) -> str:
    """공지 글 하나의 본문을 텍스트로 가져옵니다. get_notices 결과의 url을 넣으세요."""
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


# ════════════════════════════════════════════════════════════
# 2단계: 학사정보시스템(KUIS) — 내 계정으로 조회만 합니다.
# Render 환경변수 KUIS_ID, KUIS_PW 가 있어야 동작해요.
# ════════════════════════════════════════════════════════════
import time
from urllib.parse import urlencode

FORM_HEADERS = {"X-Requested-With": "XMLHttpRequest",
                "Origin": "https://kuis.konkuk.ac.kr", "Referer": "https://kuis.konkuk.ac.kr/index.do",
                "Content-Type": "application/x-www-form-urlencoded; charset=utf-8"}

KUIS = "https://kuis.konkuk.ac.kr"
# 학사정보시스템 화면이 모든 요청에 자동으로 붙이는 고정값
KUIS_FIXED = {
    "Oe2Ue": "#9e4ki", "Le093": "e&*\biu", "AWeh_3": "W^_zie", "Hd,poi": "_qw3e4",
    "EKf8_/": "Ajd%md", "WEh3m": "ekmf3", "rE\fje": "JDow871", "JKGhe8": "NuMoe6",
    "_)e7me": "ne+3|q", "3kd3Nj": "Qnd@%1",
}
SHTM = {"1학기": "B01011", "2학기": "B01012", "하계": "B01014", "동계": "B01015"}
SHTM_NAME = {v: k for k, v in SHTM.items()}

_session = {"client": None, "std_no": None, "at": 0.0}


def _kuis_post(client, path, menu_key="", dm=None, params=None):
    data = list(KUIS_FIXED.items())
    if menu_key:
        data.append(("_AUTH_MENU_KEY", menu_key))
    if dm:
        for k, v in (params or {}).items():
            data.append((f"@d1#{k}", str(v)))
        data += [("@d#", "@d1#"), ("@d1#", dm), ("@d1#tp", "dm")]
    r = client.post(KUIS + path, content=urlencode(data), timeout=20, headers=FORM_HEADERS)
    r.raise_for_status()
    return r.json()


def _login_body(uid, pw):
    return urlencode(list(KUIS_FIXED.items()) + [
        ("@d1#SINGLE_ID", uid), ("@d1#PWD", pw), ("@d1#default.locale", "ko"),
        ("@d#", "@d1#"), ("@d1#", "dsParam"), ("@d1#tp", "dm")])


def _login():
    uid, pw = os.environ.get("KUIS_ID"), os.environ.get("KUIS_PW")
    if not uid or not pw:
        raise RuntimeError("서버에 KUIS_ID / KUIS_PW 환경변수가 없어요.")
    c = httpx.Client(headers=HEADERS, follow_redirects=True)
    c.get(KUIS + "/index.do", timeout=20)
    r = c.post(KUIS + "/Login/login.do", timeout=20,
               headers=FORM_HEADERS, content=_login_body(uid, pw))
    if "otp" in r.text.lower():
        raise RuntimeError("학교에서 OTP 추가 인증을 요구했어요. 자동 로그인을 할 수 없어요.")
    info = _kuis_post(c, "/Main/onLoad.do").get("dmUserInfo") or {}
    if info.get("LOGIN_FG") != "Y" or not info.get("USER_ID"):
        snippet = r.text.replace(pw, "***")[:600]
        raise RuntimeError(f"학사정보시스템 로그인 실패. 로그인 응답({r.status_code}): {snippet}")
    _session.update(client=c, std_no=info["USER_ID"], at=time.time())


def _kuis(path, menu_key, dm=None, params=None):
    """로그인 세션을 재사용하고, 만료됐으면 다시 로그인해서 요청합니다."""
    for attempt in range(2):
        if _session["client"] is None or time.time() - _session["at"] > 90 * 60:
            _login()
        try:
            res = _kuis_post(_session["client"], path, menu_key, dm, params)
            if "ERRMSGINFO" in res and attempt == 0:
                _session["client"] = None
                continue
            return res
        except (httpx.HTTPError, ValueError):
            if attempt == 1:
                raise
            _session["client"] = None
    raise RuntimeError("학사정보시스템 요청에 실패했어요.")


def _safe(fn):
    """에러가 나도 서버가 죽지 않고, 원인을 글자로 돌려주게 합니다."""
    import functools, traceback

    @functools.wraps(fn)
    def wrap(*a, **k):
        try:
            return fn(*a, **k)
        except Exception as e:
            pw = os.environ.get("KUIS_PW") or "\0"
            tb = traceback.format_exc().replace(pw, "***")[-1200:]
            return {"오류": f"{type(e).__name__}: {str(e).replace(pw, '***')}", "상세": tb}
    return wrap


@mcp.tool()
def kuis_diagnose() -> dict:
    """[점검용] 학사정보시스템 로그인 과정을 단계별로 확인합니다."""
    uid, pw = os.environ.get("KUIS_ID", ""), os.environ.get("KUIS_PW", "")
    out = {"아이디설정됨": bool(uid), "비번설정됨": bool(pw)}
    try:
        c = httpx.Client(headers=HEADERS, follow_redirects=True)
        r0 = c.get(KUIS + "/index.do", timeout=20)
        out["접속"] = r0.status_code
        r = c.post(KUIS + "/Login/login.do", timeout=20,
                   headers=FORM_HEADERS, content=_login_body(uid, pw))
        out["로그인응답코드"] = r.status_code
        out["로그인응답"] = r.text.replace(pw or "\0", "***")[:800]
        info = _kuis_post(c, "/Main/onLoad.do").get("dmUserInfo") or {}
        out["로그인여부"] = info.get("LOGIN_FG")
    except Exception as e:
        out["오류"] = f"{type(e).__name__}: {str(e).replace(pw or chr(0), '***')}"
    return out


@mcp.tool()
@_safe
def get_graduation_status() -> dict:
    """[내 정보] 졸업 시뮬레이션: 학점, 평점, 이수구분별 기준/취득/잔여 학점."""
    _kuis("/GrdtStdSimul_V2/load.do", "1170201")
    std = _session["std_no"]
    base = _kuis("/GrdtStdSimul_V2/findSearch.do", "1170201", "dmParam",
                 {"stdNo": std, "useGrd": 0, "userId": std})
    s = (base.get("DS_GRDTSTD") or [{}])[0]
    sim = _kuis("/GrdtStdSimul_V2/findSearch2.do", "1170201", "dmParam2",
                {"stdNo": std, "corsYy": s.get("CORS_YY"), "shregCd": s.get("SHREG_CD"),
                 "mjGrdtCond": s.get("MJ_GRDT_COND")})
    return {
        "학과": s.get("DEPT_NM"), "학년": s.get("SHYR"), "등록학기수": s.get("REG_SHTM_CNT"),
        "총취득학점": s.get("ACQ_PNT"), "총평점평균": s.get("AVG_MRKS"),
        "이수구분별": [
            {"전공구분": r["MJ_DIV_NM"], "이수구분": r["POBT_DIV_NM"], "기준": r["COND_PNT"],
             "취득": r["SUM_PNT"], "잔여": r["RMD_PNT"]}
            for r in sim.get("DS_SIMUL1", [])
        ],
        "참고": "취득 학점에는 이번 학기 수강신청 학점이 포함돼요.",
    }


@mcp.tool()
@_safe
def get_semester_grades(year: int, semester: str = "2학기") -> dict:
    """[내 정보] 특정 학기 성적. semester: 1학기 / 2학기 / 하계 / 동계"""
    if semester not in SHTM:
        raise ValueError(f"semester는 {list(SHTM)} 중 하나예요.")
    # 정규학기와 계절학기는 학교 메뉴가 달라요.
    if semester in ("하계", "동계"):
        prog, menu = "GradSeasonGradeInq", "1140316"
    else:
        prog, menu = "GradNowShtmGradeInq", "1140302"
    _kuis(f"/{prog}/load.do", menu)
    res = _kuis(f"/{prog}/find.do", menu, "dmParam",
                {"curDate": time.strftime("%Y%m%d"), "basiYy": year,
                 "basiShtm": SHTM[semester], "stdNo": _session["std_no"]})
    rows = [{"과목": r.get("TYPL_KOR_NM"), "과목번호": r.get("SBJT_ID"), "학수번호": r.get("HAKSU_ID"),
             "이수구분": r.get("POBT_NM"), "학점": r.get("PNT"),
             "등급": r.get("CALCU_GRD"), "평점": r.get("CALCU_MRK"), "교수": r.get("KOR_NM")}
            for r in res.get("DS_GRADEOFSTUDENT", [])]
    graded = [r for r in rows if isinstance(r["평점"], (int, float)) and r["등급"] not in ("P", "NP")]
    pnt = sum(r["학점"] for r in graded)
    gpa = round(sum(r["평점"] * r["학점"] for r in graded) / pnt, 2) if pnt else None
    return {"학기": f"{year} {semester}", "과목": rows, "평점평균(계산)": gpa,
            "비고": None if rows else "성적이 없거나 아직 공개 전이에요."}


@mcp.tool()
@_safe
def get_all_grades(start_year: int = 2024) -> list[dict]:
    """[내 정보] 입학부터 지금까지 학기별 성적 전체 (계절학기 포함)."""
    out = []
    for y in range(start_year, int(time.strftime("%Y")) + 1):
        for sem in ["1학기", "하계", "2학기", "동계"]:
            g = get_semester_grades(y, sem)
            if "오류" in g:
                return [g]
            if g["과목"]:
                out.append(g)
    return out


@mcp.tool()
@_safe
def get_timetable(year: int = 0, semester: str = "") -> list[dict]:
    """[내 정보] 개인 강의시간표. 비워두면 이번 학기."""
    load = _kuis("/CourPersonalTimetableInq/load.do", "1130509")
    if not year or not semester:
        cur = (load.get("DS_SCOMSCHEDULEINQ") or [{}])[0]
        year = year or int(cur.get("BASI_YY", time.strftime("%Y")))
        code = cur.get("BASI_SHTM", "B01012")
    else:
        code = SHTM[semester]
    res = _kuis("/CourPersonalTimetableInq/find.do", "1130509", "dmParam",
                {"argLtYy": year, "argLtShtm": code, "argStdNo": _session["std_no"]})
    import re
    days = {"MON": "월", "TUE": "화", "WED": "수", "THU": "목", "FRI": "금", "SAT": "토"}
    slots = []  # (요일, 시작, 끝, 수업)
    for r in res.get("DS_PERSONAL", []):
        m = re.search(r"(\d{1,2}:\d{2})\s*~\s*(\d{1,2}:\d{2})", r.get("FRTOTIME") or "")
        if not m:
            continue
        for k, d in days.items():
            if r.get(k):
                slots.append((d, m.group(1).zfill(5), m.group(2).zfill(5), r[k].strip()))
    # 같은 요일·같은 수업이 이어지면 한 덩어리로 합칩니다.
    order = list(days.values())
    slots.sort(key=lambda x: (order.index(x[0]), x[1]))
    merged = []
    for d, st, en, cls in slots:
        if merged and merged[-1][0] == d and merged[-1][3] == cls and merged[-1][2] == st:
            merged[-1][2] = en
        else:
            merged.append([d, st, en, cls])
    out = []
    for d, st, en, cls in merged:
        name, _, rest = cls.partition("\n")
        room, _, prof = rest.strip("() ").partition("/")
        out.append({"요일": d, "시간": f"{st}~{en}", "과목": name.strip(),
                    "강의실": room.strip(), "교수": prof.strip()})
    return out


@mcp.tool()
@_safe
def get_syllabus(subject_no: str, year: int = 0, semester: str = "") -> dict:
    """[내 정보] 강의계획서: 성적 반영 비율, 평가방식, 교재, 주차별 계획.
    subject_no: 과목번호 4자리 (예: 디지털통상론 4101). 비워두면 이번 학기."""
    load = _kuis("/CourLecturePlanInqNew/load.do", "1130310")
    cur = (load.get("DS_SCOMSCHEDULEINQ") or [{}])[0]
    year = year or int(cur.get("BASI_YY", time.strftime("%Y")))
    code = SHTM[semester] if semester else cur.get("BASI_SHTM", "B01012")
    res = _kuis("/CourLecturePlanInqNew/find.do", "1130310", "dmParam",
                {"argLtYy": year, "argLtShtm": code, "argSbjtId": subject_no, "argCorsKorNm": ""})
    plan = (res.get("DS_COURLECTUREPLAN") or [{}])[0]
    ev = (res.get("DS_LECTUREOPEN") or [{}])[0]
    weights = {"출석": ev.get("ATND_RATE"), "중간고사": ev.get("MEXM_RATE"),
               "기말고사": ev.get("FLEXM_RATE"), "과제": ev.get("RPRT_RATE")}
    for i in range(1, 6):
        if ev.get(f"ETC{i}_RATE"):
            weights[ev.get(f"ETC{i}_NM") or f"기타{i}"] = ev[f"ETC{i}_RATE"]
    return {
        "과목": plan.get("CORS_KOR_NM"), "교수": plan.get("KOR_NM"), "이메일": plan.get("EMAIL"),
        "평가방식": {"C03001": "상대평가", "C03002": "절대평가"}.get(ev.get("APPR_MTHD_CD"), ev.get("APPR_MTHD_CD")),
        "성적반영비율(%)": {k: v for k, v in weights.items() if v},
        "출석비고": ev.get("ATND_REMK"),
        "강의안내": (plan.get("LECTURE_NOTE") or "").strip()[:1500],
        "교재": [b.get("BOOK_NM") for b in res.get("DS_BOOK", [])],
        "주차별": [f'{w.get("WEEK_NO")}주: {w.get("THEME") or ""} - {(w.get("LT_CTNT") or "").strip()}'
                   for w in res.get("DS_WEEKPLAN", [])],
    }


def self_test() -> None:
    print("게시판:", list_boards())
    for board in BOARDS:
        print(f"\n[{board}] 최근 공지 5개")
        notices = get_notices(board, limit=5)
        for n in notices:
            print(f" - {n['date']} | {n['title']}\n   {n['url']}")
        if notices:
            print("\n첫 글 본문 앞부분:")
            print(get_notice_detail(notices[0]["url"])[:300])


def kuis_test():
    import json
    print(json.dumps(get_graduation_status(), ensure_ascii=False, indent=1)[:1500])
    print(json.dumps(get_semester_grades(2025, "2학기"), ensure_ascii=False, indent=1)[:800])
    print(json.dumps(get_timetable(), ensure_ascii=False, indent=1)[:800])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        self_test()
    elif len(sys.argv) > 1 and sys.argv[1] == "kuis":
        kuis_test()
    else:
        port = int(os.environ.get("PORT", "8000"))
        # 내 성적이 담긴 서버라, 비밀 주소로만 접속되게 합니다.
        secret = os.environ.get("MCP_SECRET", "")
        path = f"/mcp-{secret}" if secret else "/mcp"
        mcp.run(transport="streamable-http", host="0.0.0.0", port=port,
                stateless_http=True, streamable_http_path=path)
