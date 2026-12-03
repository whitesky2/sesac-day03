#!/usr/bin/env python3
"""AI타임스 전체 기사 목록의 첫 10쪽을 CSV로 저장합니다.

실행:
    uv run python collect/aitimes.py

페이지마다 저장하고 진행 상태를 기록하므로 중간에 중단해도 다시 이어서
수집합니다. 기사 본문과 요약은 요청 결과에 포함되어도 저장하지 않습니다.
"""

from __future__ import annotations

import csv
import html
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen


BASE_URL = "https://www.aitimes.com"
LIST_URL = f"{BASE_URL}/news/articleList.html?view_type=sm"
AJAX_URL = f"{BASE_URL}/news/ajaxArticlePaging.php"
OUTPUT_PATH = Path(__file__).resolve().parent / "news_aitimes.csv"
PROGRESS_PATH = Path(__file__).resolve().parent / ".aitimes_progress.json"
CSV_FIELDS = ["제목", "날짜", "기자", "링크"]
MAX_PAGES = 10
LIST_PER_PAGE = 20
MIN_REQUEST_INTERVAL = 1.0
REQUEST_TIMEOUT_SECONDS = 30
MAX_RETRIES = 4
USER_AGENT = "Mozilla/5.0 (compatible; AITimesListCollector/1.0)"

_last_request_at: float | None = None


def wait_for_request_slot() -> None:
    """모든 HTTP 요청 사이에 최소 1초를 둡니다."""
    global _last_request_at
    if _last_request_at is not None:
        elapsed = time.monotonic() - _last_request_at
        if elapsed < MIN_REQUEST_INTERVAL:
            time.sleep(MIN_REQUEST_INTERVAL - elapsed)
    _last_request_at = time.monotonic()


def request_bytes(url: str) -> tuple[bytes, str]:
    """URL을 요청하고 일시적인 네트워크 오류는 제한 횟수만 재시도합니다."""
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/json,text/javascript,*/*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": LIST_URL,
        },
    )

    for attempt in range(1, MAX_RETRIES + 1):
        wait_for_request_slot()
        try:
            with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                payload = response.read()
                charset = response.headers.get_content_charset() or "utf-8"
                return payload, charset
        except HTTPError as error:
            retryable = error.code == 429 or 500 <= error.code < 600
            if not retryable or attempt == MAX_RETRIES:
                raise RuntimeError(f"HTTP {error.code}: {url}") from error
            retry_after = error.headers.get("Retry-After", "")
            delay = int(retry_after) if retry_after.isdigit() else min(2**attempt, 16)
            print(f"  HTTP {error.code}, {delay}초 뒤 재시도 ({attempt}/{MAX_RETRIES - 1})")
            time.sleep(delay)
        except (URLError, TimeoutError, ConnectionError, OSError) as error:
            if attempt == MAX_RETRIES:
                raise RuntimeError(f"요청 실패 ({MAX_RETRIES}회 시도): {error}") from error
            delay = min(2**attempt, 16)
            print(f"  네트워크 오류, {delay}초 뒤 재시도 ({attempt}/{MAX_RETRIES - 1})")
            time.sleep(delay)

    raise RuntimeError(f"요청 실패: {url}")


def get_total_articles() -> int:
    """목록 HTML에서 AJAX 요청에 필요한 전체 기사 수를 읽습니다."""
    payload, charset = request_bytes(LIST_URL)
    page_html = payload.decode(charset, errors="replace")

    match = re.search(r"params\[['\"]total['\"]\]\s*=\s*['\"]?(\d+)", page_html)
    if match is None:
        match = re.search(
            r'class=[\"\'][^\"\']*altlist-count[^\"\']*[\"\'][^>]*>.*?<strong>\s*([\d,]+)\s*</strong>',
            page_html,
            flags=re.IGNORECASE | re.DOTALL,
        )
    if match is None:
        raise RuntimeError("목록 페이지에서 전체 기사 수(total)를 찾지 못했습니다.")

    total = int(match.group(1).replace(",", ""))
    if total <= 0:
        raise RuntimeError(f"목록 페이지의 전체 기사 수가 올바르지 않습니다: {total}")
    return total


def fetch_page(page_number: int, total: int) -> list[dict[str, Any]]:
    """관찰한 더보기 AJAX 주소로 기사 목록 한 쪽을 가져옵니다."""
    query = urlencode(
        {
            "total": str(total),
            "list_per_page": str(LIST_PER_PAGE),
            "page_per_page": str(MAX_PAGES),
            "page": str(page_number),
            "view_type": "sm",
            "box_idxno": "0",
        }
    )
    payload, charset = request_bytes(f"{AJAX_URL}?{query}")
    try:
        response = json.loads(payload.decode(charset, errors="replace"))
    except json.JSONDecodeError as error:
        raise RuntimeError(f"{page_number}쪽 응답이 JSON이 아닙니다.") from error

    if not isinstance(response, dict) or response.get("result") != "success":
        message = response.get("msg", "알 수 없는 응답") if isinstance(response, dict) else "예상하지 못한 응답"
        raise RuntimeError(f"{page_number}쪽 목록 요청 실패: {message}")

    records = response.get("data")
    if not isinstance(records, list):
        raise RuntimeError(f"{page_number}쪽 응답에 기사 목록이 없습니다.")
    return records


def normalize_article(article: dict[str, Any]) -> dict[str, str]:
    """API 기사 객체에서 요구된 네 열만 골라냅니다."""
    title = html.unescape(str(article.get("title") or "")).strip()
    reporter = html.unescape(str(article.get("user_name") or "")).strip()
    link_value = str(article.get("link_url") or "").strip()
    published_date = str(article.get("pub_date") or "").strip()
    displayed_date = str(article.get("viewDateTime") or "").strip()

    date_match = re.search(r"\d{2}-\d{2}\s+(\d{2}:\d{2})$", displayed_date)
    clock = date_match.group(1) if date_match else ""
    if not clock:
        time_match = re.search(r"\b(\d{2}:\d{2})", str(article.get("approve_date") or ""))
        clock = time_match.group(1) if time_match else ""
    if not published_date:
        published_date = str(article.get("reg_date") or "")[:10]

    if not title or not reporter or not link_value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published_date) or not clock:
        raise ValueError(f"필수 목록 정보가 빠진 기사 응답입니다: {article.get('idxno', '(번호 없음)')}")

    return {
        "제목": title,
        "날짜": f"{published_date} {clock}",
        "기자": reporter,
        "링크": urljoin(BASE_URL, link_value),
    }


def load_existing_rows() -> list[dict[str, str]]:
    if not OUTPUT_PATH.exists() or OUTPUT_PATH.stat().st_size == 0:
        return []

    with OUTPUT_PATH.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != CSV_FIELDS:
            raise ValueError(
                f"기존 CSV의 열이 예상과 다릅니다. 예상: {','.join(CSV_FIELDS)}"
            )
        rows: list[dict[str, str]] = []
        seen_links: set[str] = set()
        for row in reader:
            link = (row.get("링크") or "").strip()
            if not link or link in seen_links:
                continue
            seen_links.add(link)
            rows.append({field: (row.get(field) or "").strip() for field in CSV_FIELDS})
        return rows


def load_next_page(existing_rows: list[dict[str, str]]) -> int:
    """체크포인트를 읽고, 없으면 안전하게 첫 쪽부터 중복 제거하며 복구합니다."""
    if not OUTPUT_PATH.exists():
        return 1
    if PROGRESS_PATH.exists():
        try:
            progress = json.loads(PROGRESS_PATH.read_text(encoding="utf-8"))
            next_page = int(progress.get("next_page", 1))
            return min(MAX_PAGES + 1, max(1, next_page))
        except (OSError, json.JSONDecodeError, AttributeError, TypeError, ValueError):
            print("진행 상태 파일을 읽지 못해 첫 쪽부터 기존 링크를 확인합니다.")
    elif existing_rows:
        print("진행 상태 파일이 없어 첫 쪽부터 기존 링크를 확인합니다.")
    return 1


def save_atomically(path: Path, writer_callback) -> None:
    """같은 폴더에 임시 저장한 뒤 교체해 중단 중 파일 손상을 줄입니다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8-sig" if path == OUTPUT_PATH else "utf-8",
            newline="" if path == OUTPUT_PATH else None,
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temp_path = file.name
            writer_callback(file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def save_csv(rows: list[dict[str, str]]) -> None:
    def write(file) -> None:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    save_atomically(OUTPUT_PATH, write)


def save_progress(next_page: int) -> None:
    state = {"next_page": next_page, "max_pages": MAX_PAGES}

    def write(file) -> None:
        json.dump(state, file, ensure_ascii=False)
        file.write("\n")

    save_atomically(PROGRESS_PATH, write)


def main() -> None:
    rows = load_existing_rows()
    seen_links = {row["링크"] for row in rows}
    first_page = load_next_page(rows)

    if first_page > MAX_PAGES:
        print(f"이미 {MAX_PAGES}쪽까지 저장되어 있습니다. 저장된 기사: {len(rows)}건")
        print(f"파일: {OUTPUT_PATH}")
        return

    total = get_total_articles()
    print(f"AI타임스 전체 기사 {total:,}건 중 {first_page}쪽부터 최대 {MAX_PAGES}쪽까지 수집합니다.")

    for page_number in range(first_page, MAX_PAGES + 1):
        articles = fetch_page(page_number, total)
        added = 0
        for article in articles:
            if not isinstance(article, dict):
                continue
            record = normalize_article(article)
            if record["링크"] in seen_links:
                continue
            seen_links.add(record["링크"])
            rows.append(record)
            added += 1

        save_csv(rows)
        save_progress(page_number + 1)
        print(f"{page_number}/{MAX_PAGES}쪽 저장: 새 기사 {added}건, 전체 {len(rows)}건")

        if not articles:
            print("응답에 기사가 없어 여기서 수집을 마칩니다.")
            break

    print(f"수집 결과: {OUTPUT_PATH}")
    print(f"진행 상태: {PROGRESS_PATH}")


if __name__ == "__main__":
    main()
