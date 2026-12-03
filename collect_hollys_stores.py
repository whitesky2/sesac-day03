#!/usr/bin/env python3
"""할리스 매장 목록을 페이지 단위로 수집해 CSV에 이어 저장합니다.

사용법:
    python collect_hollys_stores.py
    python collect_hollys_stores.py --output ./hollys-stores.csv

매장 지점 ID를 기준으로 기존 CSV의 매장은 건너뜁니다. 페이지별 저장은
임시 파일에 완전히 쓴 뒤 os.replace()로 교체하므로 중단되어도 기존 CSV가
부분적으로 손상되지 않습니다.
"""

from __future__ import annotations

import argparse
import csv
import os
import random
import re
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


BASE_URL = "https://www.hollys.co.kr/store/korea/korStore2.do"
FIELDS = ["지점ID", "지역", "매장명", "영업상태", "주소", "매장서비스", "전화번호", "페이지"]
MAX_PAGES = 1000
REQUEST_TIMEOUT_SECONDS = 20
MAX_RETRIES = 5
PAGE_DELAY_SECONDS = 0.15


def clean_text(value: str) -> str:
    """HTML 셀 텍스트에서 줄바꿈과 연속 공백을 정리합니다."""
    return " ".join(value.split())


class StorePageParser(HTMLParser):
    """매장 표와 페이지 이동 정보를 HTML에서 읽습니다."""

    def __init__(self, page_no: int) -> None:
        super().__init__(convert_charrefs=True)
        self.page_no = page_no
        self.in_store_table = False
        self.in_paging = False
        self.current_row: list[dict[str, object]] | None = None
        self.current_cell: dict[str, object] | None = None
        self.rows: list[list[dict[str, object]]] = []
        self.paging_text: list[str] = []
        self.has_next_block = False
        self.empty_message = False
        self.table_found = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        classes = (attrs_dict.get("class") or "").split()

        if tag == "table" and "tb_store" in classes:
            self.in_store_table = True
            self.table_found = True
        elif tag == "div" and "paging" in classes:
            self.in_paging = True
        elif self.in_paging and tag == "a":
            onclick = attrs_dict.get("onclick") or ""
            if re.search(r"paging\(\s*\d+\s*,\s*1\s*\)", onclick):
                self.has_next_block = True

        if self.in_store_table:
            if tag == "tr":
                self.current_row = []
            elif tag == "td" and self.current_row is not None:
                self.current_cell = {"text": [], "services": [], "store_id": ""}
            elif tag == "a" and self.current_cell is not None:
                onclick = attrs_dict.get("onclick") or ""
                match = re.search(r"storeView\(\s*(\d+)\s*\)", onclick)
                if match:
                    self.current_cell["store_id"] = match.group(1)
            elif tag == "img" and self.current_cell is not None:
                alt = clean_text(attrs_dict.get("alt") or "")
                services = self.current_cell["services"]
                if alt and isinstance(services, list):
                    services.append(alt)

    def handle_endtag(self, tag: str) -> None:
        if self.in_store_table:
            if tag == "td" and self.current_cell is not None:
                self.current_cell["text"] = clean_text("".join(self.current_cell["text"]))
                if self.current_row is not None:
                    self.current_row.append(self.current_cell)
                self.current_cell = None
            elif tag == "tr" and self.current_row is not None:
                self.rows.append(self.current_row)
                self.current_row = None
            elif tag == "table":
                self.in_store_table = False
        elif tag == "div" and self.in_paging:
            self.in_paging = False

    def handle_data(self, data: str) -> None:
        if self.current_cell is not None:
            self.current_cell["text"].append(data)  # type: ignore[union-attr]
        if self.in_paging:
            self.paging_text.append(data)

    def records(self) -> list[dict[str, str]]:
        records: list[dict[str, str]] = []
        for row in self.rows:
            cells = [str(cell["text"]) for cell in row]
            if len(cells) < 6:
                continue
            if "등록된 지점이 없습니다" in " ".join(cells):
                self.empty_message = True
                continue
            store_id = str(row[1].get("store_id", ""))
            if not store_id:
                # 유효 매장 행을 식별하지 못하면 조용히 누락시키지 않습니다.
                raise ValueError(f"{self.page_no}페이지에서 지점 ID를 찾지 못했습니다: {cells[1]}")
            services = row[4]["services"]
            records.append(
                {
                    "지점ID": store_id,
                    "지역": cells[0],
                    "매장명": cells[1],
                    "영업상태": cells[2],
                    "주소": cells[3],
                    "매장서비스": "|".join(services) if isinstance(services, list) else "",
                    "전화번호": cells[5],
                    "페이지": str(self.page_no),
                }
            )
        return records

    def last_page_number(self) -> int | None:
        page_numbers = [int(n) for n in re.findall(r"\d+", "".join(self.paging_text))]
        return max(page_numbers) if page_numbers else None


def fetch_page(page_no: int) -> tuple[str, StorePageParser]:
    url = f"{BASE_URL}?{urlencode({'pageNo': page_no})}"
    request = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; HollysStoreCollector/1.0)",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
        },
    )

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                html = response.read().decode(charset, errors="replace")
            parser = StorePageParser(page_no)
            parser.feed(html)
            if not parser.table_found:
                raise ValueError(f"{page_no}페이지 응답에서 매장 표를 찾지 못했습니다.")
            return html, parser
        except HTTPError as exc:
            retryable = exc.code == 429 or 500 <= exc.code < 600
            if not retryable or attempt == MAX_RETRIES:
                raise RuntimeError(f"{page_no}페이지 HTTP 오류: {exc.code}") from exc
            retry_after = exc.headers.get("Retry-After")
            delay = float(retry_after) if retry_after and retry_after.isdigit() else min(2**attempt, 16)
        except (URLError, TimeoutError, ConnectionError, OSError, ValueError) as exc:
            if attempt == MAX_RETRIES:
                raise RuntimeError(f"{page_no}페이지 요청/파싱 실패 ({MAX_RETRIES}회 재시도): {exc}") from exc
            delay = min(2**attempt, 16)

        delay += random.uniform(0.0, 0.4)
        print(f"  재시도 {attempt}/{MAX_RETRIES - 1}: {delay:.1f}초 후 다시 요청합니다.", file=sys.stderr)
        time.sleep(delay)

    raise RuntimeError(f"{page_no}페이지 요청에 실패했습니다.")


def load_existing(path: Path) -> tuple[list[dict[str, str]], set[str]]:
    if not path.exists() or path.stat().st_size == 0:
        return [], set()

    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or "지점ID" not in reader.fieldnames:
            raise ValueError(f"기존 CSV에 '지점ID' 열이 없습니다: {path}")
        rows: list[dict[str, str]] = []
        seen: set[str] = set()
        for row in reader:
            store_id = (row.get("지점ID") or "").strip()
            if not store_id or store_id in seen:
                continue
            seen.add(store_id)
            rows.append({field: (row.get(field) or "").strip() for field in FIELDS})
    return rows, seen


def save_atomically(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8-sig",
            newline="",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temp_name = file.name
            writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


def collect(output: Path) -> None:
    saved_rows, seen_ids = load_existing(output)
    if saved_rows:
        print(f"기존 자료 {len(saved_rows)}건을 불러왔습니다. 지점 ID가 이미 있는 매장은 건너뜁니다.")
    else:
        # 헤더가 있는 CSV부터 만들어 두어, 첫 요청에서 중단되어도 재실행할 수 있습니다.
        save_atomically(output, saved_rows)

    new_count = 0
    page_no = 1
    while page_no <= MAX_PAGES:
        _, parser = fetch_page(page_no)
        page_records = parser.records()
        if not page_records:
            if parser.empty_message and not parser.has_next_block:
                print(f"{page_no}페이지에 매장이 없어 수집을 마칩니다.")
                break
            raise RuntimeError(f"{page_no}페이지의 매장 데이터가 비어 있지만 마지막 페이지로 확인되지 않았습니다.")

        fresh_records = [row for row in page_records if row["지점ID"] not in seen_ids]
        if fresh_records:
            saved_rows.extend(fresh_records)
            seen_ids.update(row["지점ID"] for row in fresh_records)
            save_atomically(output, saved_rows)
            new_count += len(fresh_records)
        print(f"{page_no}페이지: {len(page_records)}건 확인, 새 매장 {len(fresh_records)}건 저장")

        last_page = parser.last_page_number()
        if not parser.has_next_block and last_page is not None and page_no >= last_page:
            break
        page_no += 1
        time.sleep(PAGE_DELAY_SECONDS)
    else:
        raise RuntimeError(f"안전 제한 {MAX_PAGES}페이지를 넘었습니다. 페이지 동작을 확인해 주세요.")

    print(f"완료: 새 매장 {new_count}건, CSV 전체 {len(saved_rows)}건")
    print(f"저장 위치: {output.resolve()}")


def main() -> int:
    default_output = Path(__file__).resolve().with_name("hollys-stores.csv")
    argument_parser = argparse.ArgumentParser(description="할리스 매장 CSV 수집기")
    argument_parser.add_argument(
        "--output",
        type=Path,
        default=default_output,
        help=f"결과 CSV 경로 (기본값: {default_output})",
    )
    args = argument_parser.parse_args()

    try:
        collect(args.output.expanduser().resolve())
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"수집 중단: {exc}", file=sys.stderr)
        print("이미 저장된 CSV는 보존되어 있습니다. 같은 명령을 다시 실행하면 이어서 수집합니다.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
