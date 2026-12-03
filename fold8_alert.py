"""
갤럭시 Z 폴드8 512GB 자급제 특가 알림 → 텔레그램

확인하는 곳
  1) 다나와 상품 페이지 최저가
  2) 뽐뿌 뽐뿌게시판 RSS (제목에 '폴드8' + '512'가 들어간 핫딜)

환경변수 (GitHub Secrets / Variables)
  TELEGRAM_TOKEN    텔레그램 봇 토큰 (필수)
  TELEGRAM_CHAT_ID  내 채팅 ID (필수)
  PRICE_LIMIT       알림 기준가, 기본 2050000
  DANAWA_PCODE      다나와 상품 코드, 기본 123606490
  TEST_MODE         "true"면 테스트 메시지만 보내고 끝
"""

import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
STATE_FILE = "state.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
PRICE_LIMIT = int(os.environ.get("PRICE_LIMIT") or 2050000)
PCODE = os.environ.get("DANAWA_PCODE") or "123606490"
TEST_MODE = os.environ.get("TEST_MODE", "").lower() == "true"

INCLUDE_ALL = ["폴드8"]
INCLUDE_ANY = ["512"]
EXCLUDE = ["울트라", "256", "중고", "케이스", "필름", "번호이동", "기기변경", "성지"]


def http_get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
        charset = r.headers.get_content_charset() or "utf-8"
    for enc in (charset, "utf-8", "euc-kr", "cp949"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="ignore")


def send_telegram(text: str) -> None:
    if not TOKEN or not CHAT_ID:
        print("텔레그램 토큰/채팅ID가 없어 전송하지 않음:\n" + text)
        return
    data = urllib.parse.urlencode({"chat_id": CHAT_ID, "text": text}).encode()
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    with urllib.request.urlopen(url, data=data, timeout=20) as r:
        print("텔레그램 전송:", r.status)


def won(n: int) -> str:
    return f"{n:,}원"


def load_state() -> dict:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def danawa_lowest():
    html = http_get(f"https://prod.danawa.com/info/?pcode={PCODE}")
    patterns = [
        r'"lowPrice"\s*:\s*"?(\d{6,8})',
        r'class="lwst_prc"[^>]*>\s*<[^>]*>\s*<em[^>]*>([\d,]+)',
        r'class="prc_c"[^>]*>([\d,]+)',
        r'최저가[^0-9]{0,80}?([\d]{1,3}(?:,\d{3}){2})',
    ]
    for p in patterns:
        m = re.search(p, html, re.S)
        if m:
            price = int(m.group(1).replace(",", ""))
            if 1_000_000 <= price <= 4_000_000:
                return price
    print("다나와 가격을 찾지 못함 (페이지 구조 변경 가능성)")
    return None


def title_matches(title: str) -> bool:
    t = title.replace(" ", "")
    if not all(k in t for k in INCLUDE_ALL):
        return False
    if not any(k in t for k in INCLUDE_ANY):
        return False
    return not any(k in t for k in EXCLUDE)


def price_in_title(title: str):
    m = re.search(r"([\d]{1,3}(?:,\d{3})+|\d{6,8})\s*원", title)
    if m:
        return int(m.group(1).replace(",", ""))
    m = re.search(r"(\d{3}(?:\.\d)?)\s*만", title)
    if m:
        return int(float(m.group(1)) * 10000)
    return None


def ppomppu_deals():
    root = ET.fromstring(http_get("https://www.ppomppu.co.kr/rss.php?id=ppomppu"))
    deals = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if title_matches(title):
            deals.append({"title": title, "link": link, "price": price_in_title(title)})
    return deals


def main() -> int:
    now = datetime.now(KST).strftime("%m/%d %H:%M")

    if TEST_MODE:
        send_telegram(f"✅ 폴드8 특가 알림 테스트 ({now})\n이 메시지가 보이면 텔레그램 알림이 정상입니다.\n"
                      f"기준가: {won(PRICE_LIMIT)} 이하")
        return 0

    state = load_state()
    alerts = []

    try:
        price = danawa_lowest()
        print("다나와 최저가:", price)
        if price:
            state["danawa_last_price"] = price
            if price <= PRICE_LIMIT and price != state.get("danawa_alerted_price"):
                alerts.append(f"📉 다나와 최저가 {won(price)}\n(기준 {won(PRICE_LIMIT)} 이하)\n"
                              f"https://prod.danawa.com/info/?pcode={PCODE}")
                state["danawa_alerted_price"] = price
            elif price > PRICE_LIMIT:
                state.pop("danawa_alerted_price", None)
    except Exception as e:
        print("다나와 확인 실패:", e)

    try:
        seen = set(state.get("ppomppu_seen", []))
        for d in ppomppu_deals():
            if d["link"] in seen:
                continue
            seen.add(d["link"])
            if d["price"] is None or d["price"] <= PRICE_LIMIT:
                p = won(d["price"]) if d["price"] else "가격 미표기"
                alerts.append(f"🔥 뽐뿌 핫딜 ({p})\n{d['title']}\n{d['link']}")
        state["ppomppu_seen"] = list(seen)[-200:]
    except Exception as e:
        print("뽐뿌 확인 실패:", e)

    for a in alerts:
        send_telegram(f"[폴드8 512GB 특가 · {now}]\n{a}")
    if not alerts:
        print(f"기준 충족 특가 없음 ({now})")

    state["last_checked"] = now
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
