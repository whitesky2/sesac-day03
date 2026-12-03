from pathlib import Path
import sys

import streamlit as st

APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from resume.solar import SolarAPIError, load_api_key, request_solar


SAMPLE_DIR = APP_DIR / "samples"


def read_sample(filename: str) -> str:
    path = SAMPLE_DIR / filename
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def render_result(result: dict) -> None:
    st.markdown("## 첨삭 결과")
    st.caption("Solar가 제안한 문장입니다. 제출 전 사실과 표현을 직접 확인해 주세요.")
    st.text_area(
        "수정된 자기소개서",
        value=result["revised_letter"],
        height=240,
        key="solar-revised-letter",
    )

    st.markdown("### 수정한 이유")
    st.write(result["change_summary"])

    st.markdown("### 공고와 연결한 경험")
    if not result["job_matches"]:
        st.info("입력한 경험과 직접 연결되는 공고 요건을 찾지 못했습니다.")
    for match in result["job_matches"]:
        with st.container(border=True):
            st.markdown(f"**공고 요건 · {match['requirement']}**")
            st.write(f"입력한 근거: {match['evidence']}")
            st.write(match["connection"])


def main() -> None:
    st.set_page_config(page_title="자소서 첨삭", page_icon="이", layout="wide")
    st.markdown(
        """
        <style>
        :root { color-scheme: light; }
        .stApp { background: #E8DCC7; color: #34402F; }
        [data-testid="stAppViewContainer"], [data-testid="stHeader"] { background: #E8DCC7; }
        [data-testid="stWidgetLabel"] p, label, .stMarkdown p { color: #34402F; }
        [data-testid="stTextArea"] textarea, [data-testid="stNumberInput"] input {
            background: rgba(250,247,238,.8); color: #34402F; border-color: rgba(52,64,47,.2);
        }
        [data-testid="stTextArea"] textarea:focus, [data-testid="stNumberInput"] input:focus {
            border-color: #8B9D83; box-shadow: 0 0 0 3px rgba(139,157,131,.19);
        }
        div[data-testid="stButton"] button {
            min-height: 2.75rem; border: 0; border-radius: 13px;
            color: #F7F2E9; background: #606C38; font-weight: 700;
        }
        div[data-testid="stButton"] button:hover { background: #4E592D; color: #F7F2E9; }
        [data-testid="stVerticalBlockBorderWrapper"] { border-color: rgba(52,64,47,.18); background: rgba(250,247,238,.42); }
        .stCaption { color: #68705E; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("### 자소서 첨삭 웹앱")
    st.title("내 경험이, 공고에 맞는 이야기로.")
    st.caption("자소서·채용 공고·회사 정보와 내 경력을 바탕으로 첨삭합니다. 입력은 텍스트로만 받습니다.")

    letter_column, context_column, notes_column = st.columns([1.05, .9, .9], gap="medium")
    with letter_column:
        with st.container(border=True):
            st.markdown("#### 자기소개서")
            st.caption("예시 자료가 입력돼 있습니다. 직접 고쳐 쓰세요.")
            cover_letter = st.text_area(
                "지원 문항의 자기소개서",
                value=read_sample("cover-letter.txt"),
                height=260,
                key="cover-letter-input",
            )
        with st.container(border=True):
            st.markdown("#### 내 경력과 경험")
            st.caption("수업, 활동, 봉사, 프로젝트 경험도 적을 수 있습니다.")
            experience = st.text_area(
                "경험, 맡은 일, 결과",
                value="학과 소식지 제작에 참여했습니다. 독자 설문 응답 50개를 읽고 자주 나온 불편을 세 가지로 묶었습니다. 도서관 무인 대출기 안내 봉사에서는 처음 사용하는 이용자들이 막히는 화면을 살폈습니다.",
                height=200,
                key="experience-input",
            )

    with context_column:
        with st.container(border=True):
            st.markdown("#### 채용 공고")
            job_posting = st.text_area(
                "채용 공고 내용",
                value=read_sample("job-posting.txt"),
                height=300,
                key="job-posting-input",
            )
        with st.container(border=True):
            st.markdown("#### 회사 정보")
            company_info = st.text_area(
                "회사 소개와 중요하게 생각하는 점",
                value=read_sample("company-info.txt"),
                height=180,
                key="company-info-input",
            )
        max_characters = st.number_input(
            "첨삭 글자 수 제한",
            min_value=100,
            max_value=5000,
            value=500,
            step=100,
        )
        submitted = st.button("첨삭하기", use_container_width=True)

    with notes_column:
        with st.container(border=True):
            st.markdown("#### 첨삭 기준")
            st.markdown("**사용자 관점**\n\n불편을 발견하고 정리한 경험이 있는지 살펴봅니다.")
            st.markdown("**구체적인 전달**\n\n행동과 결과가 분명하게 읽히는지 확인합니다.")
            st.markdown("**회사와의 연결**\n\n회사 정보에 담긴 가치와 경험을 연결합니다.")
        with st.container(border=True):
            st.markdown("#### 자료 연결 상태")
            inputs = (cover_letter, job_posting, company_info, experience)
            ready_count = sum(bool(value.strip()) for value in inputs)
            st.write("자기소개서 · 공고 · 회사 정보 · 내 경험")
            st.progress(ready_count / len(inputs), text=f"{ready_count} / {len(inputs)}개 자료 입력")
            st.caption("첨삭 전에 생성된 문장과 경험 근거를 직접 확인해 주세요.")

    if submitted:
        missing = [
            label
            for label, value in (
                ("자기소개서", cover_letter),
                ("채용 공고", job_posting),
                ("회사 정보", company_info),
                ("내 경력과 경험", experience),
            )
            if not value.strip()
        ]
        if missing:
            st.warning("다음 내용을 입력해 주세요: " + ", ".join(missing))
        else:
            try:
                api_key = load_api_key()
                with st.spinner("Solar Mini 4가 공고와 경험을 비교하고 있어요…"):
                    result = request_solar(
                        api_key=api_key,
                        cover_letter=cover_letter,
                        job_posting=job_posting,
                        company_info=company_info,
                        experience=experience,
                        max_characters=int(max_characters),
                    )
                st.session_state["resume-review-result"] = result
            except SolarAPIError as error:
                st.error(str(error))

    result = st.session_state.get("resume-review-result")
    if result:
        st.divider()
        render_result(result)


main()
