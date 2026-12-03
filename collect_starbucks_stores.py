#!/usr/bin/env python3
"""스타벅스 코리아 매장 JSON API를 조회해 CSV에 이어 저장합니다.

사용법:
    python3 collect_starbucks_stores.py
    python3 collect_starbucks_stores.py --output ./starbucks-stores.csv

사이트 지도 페이지의 getSidoList.do와 getStore.do를 사용합니다. 시/도 단위로
조회하고 매장 코드(s_code)를 중복 키로 삼아 이미 CSV에 있는 매장은 건너뜁니다.
각 시/도 처리 후 CSV를 원자적으로 저장하므로 재실행해 누락분을 이어 받을 수
있습니다. 별도 Python 패키지는 필요 없고, TLS 검증은 시스템 curl에 맡깁니다.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


BASE_URL = "https://www.starbucks.co.kr"
SIDO_ENDPOINT = f"{BASE_URL}/store/getSidoList.do"
STORE_ENDPOINT = f"{BASE_URL}/store/getStore.do"
REQUEST_TIMEOUT_SECONDS = 30
MAX_RETRIES = 5
REQUEST_DELAY_SECONDS = 0.2
MAX_REGION_STORES = 1000

# JSON API의 응답 필드에서 CSV 열로 옮길 값들.
FIELD_MAP = [
    ("매장코드", "s_code"),
    ("사업장코드", "s_biz_code"),
    ("매장명", "s_name"),
    ("시도코드", "sido_code"),
    ("시도", "sido_name"),
    ("구군코드", "gugun_code"),
    ("구군", "gugun_name"),
    ("지번주소", "addr"),
    ("도로명주소", "doro_address"),
    ("전화번호", "tel"),
    ("배달문의전화", "dlvry_call_cntr_phno"),
    ("팩스", "fax"),
    ("위도", "lat"),
    ("경도", "lot"),
    ("개점일", "open_dt"),
    ("주차정보", "park_info"),
    ("매장특성코드", "theme_state"),
    ("신규매장상태", "new_state"),
    ("신규아이콘", "new_icon"),
    ("매장구역코드", "store_area_code"),
    ("매장구역명", "store_area_name"),
    ("사이렌오더가능여부", "my_siren_order_store_yn"),
    ("특수매장구분", "whcroad_yn"),
    ("대표이미지경로", "defaultimage"),
    ("추가이미지경로", "etcimage"),
]
CSV_FIELDS = [label for label, _ in FIELD_MAP]


def request_json(url: str, form_data: dict[str, str]) -> dict[str, Any]:
    """폼 POST로 JSON을 요청하고 일시적 오류는 지수 backoff로 재시도합니다."""
    curl = shutil.which("curl")
    if not curl:
        raise RuntimeError("시스템 curl을 찾을 수 없습니다. macOS/Linux에 curl을 설치해 주세요.")

    command = [
        curl,
        "--silent",
        "--show-error",
        "--max-time",
        str(REQUEST_TIMEOUT_SECONDS),
        "--write-out",
        "\n%{http_code}",
        "--request",
        "POST",
        "--header",
        "User-Agent: Mozilla/5.0 (compatible; StarbucksStoreCollector/1.0)",
        "--header",
        f"Referer: {BASE_URL}/store/store_map.do",
        "--header",
        f"Origin: {BASE_URL}",
        "--header",
        "X-Requested-With: XMLHttpRequest",
        "--header",
        "Accept: application/json, text/javascript, */*; q=0.01",
        "--header",
        "Content-Type: application/x-www-form-urlencoded; charset=UTF-8",
    ]
    for key, value in form_data.items():
        command.extend(["--data-urlencode", f"{key}={value}"])
    command.append(url)

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=REQUEST_TIMEOUT_SECONDS + 5,
                check=False,
            )
            payload, separator, status_text = response.stdout.rpartition("\n")
            if not separator:
                payload, status_text = response.stdout, "000"
            try:
                status = int(status_text.strip())
            except ValueError:
                status = 0

            if response.returncode != 0 or status < 200 or status >= 300:
                message = response.stderr.strip() or f"HTTP {status}"
                retryable = status == 0 or status == 429 or 500 <= status < 600
                if not retryable or attempt == MAX_RETRIES:
                    raise RuntimeError(f"HTTP {status}: {message}")
                delay = min(2**attempt, 20)
                delay += random.uniform(0.0, 0.5)
                print(f"  네트워크/API 오류, {delay:.1f}초 후 재시도 ({attempt}/{MAX_RETRIES - 1})", file=sys.stderr)
                time.sleep(delay)
                continue

            result = json.loads(payload)
            if not isinstance(result, dict):
                raise ValueError("API 응답이 JSON 객체가 아닙니다.")
            return result
        except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError, ValueError) as exc:
            if attempt == MAX_RETRIES:
                raise RuntimeError(f"요청 실패 ({MAX_RETRIES}회 재시도): {exc}") from exc
            delay = min(2**attempt, 20)
            delay += random.uniform(0.0, 0.5)
            print(f"  네트워크/API 오류, {delay:.1f}초 후 재시도 ({attempt}/{MAX_RETRIES - 1})", file=sys.stderr)
            time.sleep(delay)

    raise RuntimeError(f"요청 실패: {url}")


def load_existing(path: Path) -> tuple[list[dict[str, str]], set[str]]:
    """기존 CSV를 읽고 이미 저장된 매장 코드 집합을 만듭니다."""
    if not path.exists() or path.stat().st_size == 0:
        return [], set()

    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or "매장코드" not in reader.fieldnames:
            raise ValueError(f"기존 CSV에 '매장코드' 열이 없습니다: {path}")
        rows: list[dict[str, str]] = []
        seen: set[str] = set()
        for row in reader:
            store_code = (row.get("매장코드") or "").strip()
            if not store_code or store_code in seen:
                continue
            seen.add(store_code)
            rows.append({field: (row.get(field) or "").strip() for field in CSV_FIELDS})
    return rows, seen


def save_atomically(path: Path, rows: list[dict[str, str]]) -> None:
    """동일 폴더 임시 파일을 완성한 후 교체하여 부분 CSV를 방지합니다."""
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
            writer = csv.DictWriter(file, fieldnames=CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


def get_regions() -> list[dict[str, str]]:
    result = request_json(
        SIDO_ENDPOINT,
        {"rndCod": f"{random.getrandbits(48):012x}"},
    )
    regions = result.get("list")
    if not isinstance(regions, list) or not regions:
        raise RuntimeError("시/도 목록 API가 비어 있거나 예상과 다른 응답을 반환했습니다.")
    normalized = [
        {"code": str(region.get("sido_cd") or ""), "name": str(region.get("sido_nm") or "")}
        for region in regions
        if region.get("sido_cd") and region.get("sido_nm")
    ]
    if not normalized:
        raise RuntimeError("시/도 목록에서 유효한 지역 코드를 찾지 못했습니다.")
    return normalized


def get_region_stores(region_code: str) -> list[dict[str, Any]]:
    """시/도 코드별 매장 목록을 한 번에 가져옵니다 (API 상한 1,000건)."""
    form = {
        "in_biz_cds": "0",
        "in_scodes": "0",
        "ins_lat": "37.56682",
        "ins_lng": "126.97865",
        "search_text": "",
        "p_sido_cd": region_code,
        "p_gugun_cd": "",
        "isError": "true",
        "in_distance": "0",
        "in_biz_cd": "",
        "iend": str(MAX_REGION_STORES),
        "searchType": "C",
        "set_date": "",
        "rndCod": f"{random.getrandbits(48):012x}",
    }
    result = request_json(f"{STORE_ENDPOINT}?r={random.getrandbits(48):012x}", form)
    records = result.get("list")
    if not isinstance(records, list):
        raise RuntimeError(f"지역 코드 {region_code}: 매장 목록이 포함되지 않은 응답입니다.")
    stores = [record for record in records if isinstance(record, dict) and record.get("s_code")]
    if len(stores) >= MAX_REGION_STORES:
        raise RuntimeError(
            f"지역 코드 {region_code}: {MAX_REGION_STORES}건에 도달해 결과가 잘렸을 수 있습니다. API 조회 한도를 조정해 주세요."
        )
    return stores


def to_csv_row(record: dict[str, Any]) -> dict[str, str]:
    row: dict[str, str] = {}
    for label, key in FIELD_MAP:
        value = record.get(key)
        row[label] = "" if value is None else str(value).strip()
    return row


def collect(output: Path) -> None:
    rows, seen_codes = load_existing(output)
    if rows:
        print(f"기존 CSV에서 매장 {len(rows)}건을 확인했습니다. 매장코드가 있으면 건너뜁니다.")
    else:
        # 첫 네트워크 요청 전에 CSV 헤더를 준비합니다.
        save_atomically(output, rows)

    regions = get_regions()
    print(f"시/도 {len(regions)}곳을 조회합니다.")
    added = 0

    for index, region in enumerate(regions, start=1):
        stores = get_region_stores(region["code"])
        if not stores:
            raise RuntimeError(f"{region['name']} API 응답에 매장 데이터가 없습니다. 부분 응답일 수 있어 중단합니다.")

        fresh: list[dict[str, str]] = []
        for record in stores:
            code = str(record.get("s_code") or "").strip()
            if not code:
                raise RuntimeError(f"{region['name']} 응답에 매장 코드가 없는 레코드가 있습니다.")
            if code in seen_codes:
                continue
            fresh.append(to_csv_row(record))
            seen_codes.add(code)

        if fresh:
            rows.extend(fresh)
            save_atomically(output, rows)
            added += len(fresh)
        print(f"[{index}/{len(regions)}] {region['name']}: API {len(stores)}건, 새 매장 {len(fresh)}건 저장")
        time.sleep(REQUEST_DELAY_SECONDS)

    if not rows:
        raise RuntimeError("수집된 매장이 없습니다. 기존 CSV를 변경하지 않았습니다.")

    print(f"완료: 새 매장 {added}건, CSV 전체 {len(rows)}건")
    print(f"저장 위치: {output.resolve()}")


def main() -> int:
    default_output = Path(__file__).resolve().with_name("starbucks-stores.csv")
    parser = argparse.ArgumentParser(description="스타벅스 전국 매장 CSV 수집기")
    parser.add_argument(
        "--output",
        type=Path,
        default=default_output,
        help=f"결과 CSV 경로 (기본값: {default_output})",
    )
    args = parser.parse_args()

    try:
        collect(args.output.expanduser().resolve())
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"수집 중단: {exc}", file=sys.stderr)
        print("기존 CSV는 보존되어 있습니다. 같은 명령으로 다시 실행하면 새 매장만 이어서 저장합니다.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
