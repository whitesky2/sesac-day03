"""터미널에서 Solar Mini 4와 멀티턴 면접 연습을 합니다."""

import json
import os
import ssl
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    import certifi
except ImportError:
    TLS_CONTEXT = ssl.create_default_context()
else:
    TLS_CONTEXT = ssl.create_default_context(cafile=certifi.where())


API_URL = "https://api.upstage.ai/v1/chat/completions"
MODEL = "solar-mini-4"
SYSTEM_PROMPT = """너는 한국어로 진행하는 친절하고 현실적인 IT 직무 면접관이다.
사용자가 지원 직무와 경험을 말하면 그에 맞춰 면접을 진행한다.
아직 면접 맥락이 없으면 먼저 지원 직무와 관련 경험을 묻는다.
한 번에 질문은 하나만 하고, 답변을 들은 뒤 답변 내용에 근거해 구체적인 꼬리 질문을 한다.
면접관처럼 자연스럽고 간결하게 말하며, 지원자의 답을 대신 만들어 주지 않는다.
사용자가 피드백을 요청하면 잘한 점과 개선점을 짧게 설명한 뒤 다음 질문을 한다."""


def read_env_file(path):
    """필요한 키만 .env에서 읽습니다. 외부 dotenv 패키지는 쓰지 않습니다."""
    if not path.is_file():
        return None

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, separator, value = line.partition("=")
        if separator and name.strip() == "UPSTAGE_API_KEY":
            return value.strip().strip("\"'")
    return None


def get_api_key():
    """환경 변수, day03의 .env, day02의 .env 순으로 API 키를 찾습니다."""
    key = os.getenv("UPSTAGE_API_KEY")
    if key:
        return key

    project_dir = Path(__file__).resolve().parents[1]
    day02_env = project_dir.parent / "sesac-day02" / ".env"
    for env_path in (project_dir / ".env", day02_env):
        key = read_env_file(env_path)
        if key:
            return key
    return None


def chat(messages, api_key):
    """대화 기록 전체를 Solar Mini 4에 보내고 답변 문자열을 돌려줍니다."""
    body = json.dumps(
        {"model": MODEL, "messages": messages, "temperature": 0.6},
        ensure_ascii=False,
    ).encode("utf-8")
    request = Request(
        API_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=60, context=TLS_CONTEXT) as response:
        result = json.loads(response.read().decode("utf-8"))
    return result["choices"][0]["message"]["content"].strip()


def main():
    api_key = get_api_key()
    if not api_key:
        raise SystemExit(
            "UPSTAGE_API_KEY를 찾을 수 없습니다. 환경 변수나 "
            "../sesac-day02/.env 파일을 확인해 주세요."
        )

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    turn_count = 0

    print("Solar Mini 4 멀티턴 면접 연습")
    print("지원 직무와 경험을 입력하면 면접을 시작합니다.")
    print("명령어: 다시 시작 | 종료\n")

    while True:
        try:
            text = input("나: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n면접 연습을 마칩니다.")
            break

        if not text:
            continue
        if text == "종료":
            print(f"면접을 마칩니다. 모두 {turn_count}턴 대화했습니다.")
            break
        if text == "다시 시작":
            messages = [{"role": "system", "content": SYSTEM_PROMPT}]
            turn_count = 0
            print("대화를 초기화했습니다. 지원 직무와 경험을 입력해 주세요.\n")
            continue

        messages.append({"role": "user", "content": text})
        try:
            answer = chat(messages, api_key)
        except HTTPError as error:
            messages.pop()
            print(f"API 요청에 실패했습니다 (HTTP {error.code}). 잠시 후 다시 시도해 주세요.\n")
            continue
        except (URLError, TimeoutError, json.JSONDecodeError, KeyError, IndexError) as error:
            messages.pop()
            print(f"응답을 처리하지 못했습니다: {error}\n")
            continue

        messages.append({"role": "assistant", "content": answer})
        turn_count += 1
        print(f"면접관: {answer}")
        print(f"[{turn_count}턴]\n")


if __name__ == "__main__":
    main()
