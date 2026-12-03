import calendar
import html
import sqlite3
from datetime import date
from pathlib import Path

import streamlit as st


APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR / "todos.db"
KOREAN_WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")


def connect_db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_db():
    with connect_db() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS todos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                due_date TEXT NOT NULL,
                completed INTEGER NOT NULL DEFAULT 0
            )
            """
        )


def get_todos():
    with connect_db() as connection:
        return connection.execute(
            "SELECT id, title, due_date, completed FROM todos ORDER BY id"
        ).fetchall()


def insert_todo(title, due_date):
    with connect_db() as connection:
        connection.execute(
            "INSERT INTO todos (title, due_date) VALUES (?, ?)",
            (title, due_date.isoformat()),
        )


def update_todo(todo_id, title, due_date):
    with connect_db() as connection:
        connection.execute(
            "UPDATE todos SET title = ?, due_date = ? WHERE id = ?",
            (title, due_date.isoformat(), todo_id),
        )


def set_completed(todo_id, completed):
    with connect_db() as connection:
        connection.execute(
            "UPDATE todos SET completed = ? WHERE id = ?",
            (int(completed), todo_id),
        )


def delete_todo(todo_id):
    with connect_db() as connection:
        connection.execute("DELETE FROM todos WHERE id = ?", (todo_id,))


def parse_iso_date(value):
    return date.fromisoformat(value)


def align_month(day):
    st.session_state.calendar_month = day.replace(day=1)


def render_calendar(todos, selected_day):
    visible_month = st.session_state.calendar_month
    counts = {}
    for todo in todos:
        counts[todo["due_date"]] = counts.get(todo["due_date"], 0) + 1

    previous, month_title, following, today_button = st.columns([1.2, 2.1, 1.2, 0.8])
    with previous:
        if st.button("이전 달", use_container_width=True):
            year, month = visible_month.year, visible_month.month - 1
            if month == 0:
                year, month = year - 1, 12
            st.session_state.calendar_month = date(year, month, 1)
            st.rerun()
    with month_title:
        st.markdown(
            f'<div class="month-title">{visible_month.year}년 {visible_month.month}월</div>',
            unsafe_allow_html=True,
        )
    with following:
        if st.button("다음 달", use_container_width=True):
            year, month = visible_month.year, visible_month.month + 1
            if month == 13:
                year, month = year + 1, 1
            st.session_state.calendar_month = date(year, month, 1)
            st.rerun()
    with today_button:
        if st.button("오늘", use_container_width=True):
            today = date.today()
            st.session_state.selected_day = today
            align_month(today)
            st.rerun()

    weekday_columns = st.columns(7)
    for index, label in enumerate(("일", "월", "화", "수", "목", "금", "토")):
        weekday_columns[index].markdown(f'<div class="weekday">{label}</div>', unsafe_allow_html=True)

    month_rows = calendar.Calendar(firstweekday=calendar.SUNDAY).monthdayscalendar(
        visible_month.year, visible_month.month
    )
    for week in month_rows:
        day_columns = st.columns(7)
        for column_index, calendar_day in enumerate(week):
            with day_columns[column_index]:
                if calendar_day == 0:
                    st.markdown('<div class="empty-day"></div>', unsafe_allow_html=True)
                    continue

                current_day = date(visible_month.year, visible_month.month, calendar_day)
                is_today = current_day == date.today()
                label_lines = [str(calendar_day)]
                if is_today:
                    label_lines.append("오늘")
                count = counts.get(current_day.isoformat(), 0)
                if count:
                    label_lines.append(f"{count}개")
                if st.button(
                    "\n".join(label_lines),
                    key=f"calendar-{current_day.isoformat()}",
                    type="primary" if current_day == selected_day else "secondary",
                    use_container_width=True,
                ):
                    st.session_state.selected_day = current_day
                    st.rerun()


@st.dialog("할 일 수정")
def show_edit_dialog(todo):
    todo_id = todo["id"]
    title_key = f"edit-title-{todo_id}"
    date_key = f"edit-date-{todo_id}"
    with st.form(f"edit-form-{todo_id}"):
        st.text_input("할 일 제목", value=todo["title"], key=title_key)
        st.date_input("마감 날짜", value=parse_iso_date(todo["due_date"]), key=date_key)
        save, cancel = st.columns(2)
        with save:
            submitted = st.form_submit_button("저장", type="primary", use_container_width=True)
        with cancel:
            canceled = st.form_submit_button("취소", use_container_width=True)

    if submitted:
        title = st.session_state[title_key].strip()
        if not title:
            st.warning("할 일 제목을 적어 주세요.")
            return
        new_date = st.session_state[date_key]
        update_todo(todo_id, title, new_date)
        st.session_state.selected_day = new_date
        align_month(new_date)
        st.session_state.editing_todo_id = None
        st.rerun()
    if canceled:
        st.session_state.editing_todo_id = None
        st.rerun()


@st.dialog("할 일 삭제")
def show_delete_dialog(todo):
    st.write("이 할 일을 삭제할까요?")
    st.markdown(f'<div class="delete-title">{html.escape(todo["title"])}</div>', unsafe_allow_html=True)
    confirm, cancel = st.columns(2)
    with confirm:
        delete_clicked = st.button("삭제", type="primary", use_container_width=True, key="confirm-delete")
    with cancel:
        cancel_clicked = st.button("취소", use_container_width=True, key="cancel-delete")
    if delete_clicked:
        delete_todo(todo["id"])
        st.session_state.deleting_todo_id = None
        st.rerun()
    if cancel_clicked:
        st.session_state.deleting_todo_id = None
        st.rerun()


def render_todo_list(todos, selected_day):
    day_todos = [todo for todo in todos if todo["due_date"] == selected_day.isoformat()]
    weekday = (selected_day.weekday() + 1) % 7
    st.markdown(
        f'<h2 class="list-title">{selected_day.month}월 {selected_day.day}일({("일", "월", "화", "수", "목", "금", "토")[weekday]}) 할 일</h2>',
        unsafe_allow_html=True,
    )
    completed_count = sum(bool(todo["completed"]) for todo in day_todos)
    st.markdown(f"완료 {completed_count}개 / 전체 {len(day_todos)}개")

    selected_view = st.radio(
        "보기",
        ("전체", "진행 중", "완료"),
        horizontal=True,
        key="todo-view",
    )

    if not day_todos:
        st.info("이 날짜에는 할 일이 없습니다.")
        return

    if selected_view == "진행 중":
        visible_todos = [todo for todo in day_todos if not todo["completed"]]
        empty_message = "진행 중인 할 일이 없습니다."
    elif selected_view == "완료":
        visible_todos = [todo for todo in day_todos if todo["completed"]]
        empty_message = "완료한 할 일이 없습니다."
    else:
        visible_todos = day_todos
        empty_message = ""

    if not visible_todos:
        st.info(empty_message)
        return

    for todo in visible_todos:
        todo_id = todo["id"]
        check_column, title_column, edit_column, delete_column = st.columns([0.08, 0.62, 0.15, 0.15])
        with check_column:
            checked = st.checkbox(
                f"완료: {todo['title']}",
                value=bool(todo["completed"]),
                key=f"completed-{todo_id}",
                label_visibility="collapsed",
            )
            if checked != bool(todo["completed"]):
                set_completed(todo_id, checked)
                st.rerun()
        with title_column:
            title_class = "todo-title completed" if todo["completed"] else "todo-title"
            st.markdown(
                f'<div class="{title_class}">{html.escape(todo["title"])}</div>',
                unsafe_allow_html=True,
            )
        with edit_column:
            if st.button("수정", key=f"edit-{todo_id}", use_container_width=True):
                st.session_state.pop(f"edit-title-{todo_id}", None)
                st.session_state.pop(f"edit-date-{todo_id}", None)
                st.session_state.editing_todo_id = todo_id
                st.rerun()
        with delete_column:
            if st.button("삭제", key=f"delete-{todo_id}", use_container_width=True):
                st.session_state.deleting_todo_id = todo_id
                st.rerun()


def main():
    st.set_page_config(page_title="할 일", page_icon="✓", layout="wide")
    initialize_db()
    st.markdown(
        """
        <style>
        :root { color-scheme: light; }
        .stApp { background: #ffffff; color: #202124; font-family: "Helvetica Neue", Helvetica, Arial, sans-serif; }
        [data-testid="stAppViewContainer"] { background: #ffffff; }
        [data-testid="stHeader"] { background: #ffffff; }
        [data-testid="stWidgetLabel"] p, label, .stMarkdown p { color: #202124; }
        [data-testid="stTextInput"] input, [data-testid="stDateInput"] input {
            background: #ffffff; color: #202124; border-color: #c9cdd2;
        }
        [data-testid="stRadio"] label { color: #202124; }
        div[data-testid="stButton"] button, div[data-testid="stFormSubmitButton"] button {
            min-height: 2.75rem; border-color: #d1d4d8; color: #202124;
        }
        div[data-testid="stButton"] button[kind="primary"],
        div[data-testid="stFormSubmitButton"] button[kind="primary"] {
            background: #E4002B; border-color: #E4002B; color: #ffffff;
        }
        div[data-testid="stButton"] button p {
            white-space: pre-wrap !important; overflow: visible !important;
            text-overflow: clip !important; line-height: 1.35; word-break: keep-all;
        }
        .month-title { text-align: center; font-size: 1.6rem; font-weight: 700; padding: .25rem 0; }
        .weekday { text-align: center; font-weight: 700; border-bottom: 1px solid #d6d8dc; padding: .5rem 0; }
        .empty-day { min-height: 5.15rem; }
        .list-title { font-size: 1.55rem; line-height: 1.35; margin: .25rem 0 .6rem; }
        .todo-title { min-height: 2.75rem; display: flex; align-items: center; line-height: 1.5; overflow-wrap: anywhere; padding: .25rem 0; }
        .todo-title.completed { color: #777d85; text-decoration: line-through; }
        .delete-title { border-left: 3px solid #E4002B; padding: .5rem .75rem; line-height: 1.5; overflow-wrap: anywhere; }
        @media (max-width: 900px) {
            .block-container { padding-left: 1rem; padding-right: 1rem; }
            .month-title { font-size: 1.2rem; }
            div[data-testid="stButton"] button { padding-left: .2rem; padding-right: .2rem; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    today = date.today()
    st.session_state.setdefault("selected_day", today)
    st.session_state.setdefault("calendar_month", today.replace(day=1))
    st.session_state.setdefault("editing_todo_id", None)
    st.session_state.setdefault("deleting_todo_id", None)

    st.title("할 일")
    selected_day = st.session_state.selected_day

    with st.form("add-todo-form", clear_on_submit=True):
        title_column, date_column, add_column = st.columns([5.2, 2.2, 1.0])
        with title_column:
            new_title = st.text_input("할 일 제목", placeholder="예: 3일차 실습 자료 미리 읽기")
        with date_column:
            new_due_date = st.date_input(
                "마감 날짜",
                value=selected_day,
                key=f"add-date-{selected_day.isoformat()}",
            )
        with add_column:
            st.markdown('<div class="add-button-spacer"></div>', unsafe_allow_html=True)
            add_clicked = st.form_submit_button("추가", type="primary", use_container_width=True)

    if add_clicked:
        clean_title = new_title.strip()
        if not clean_title:
            st.warning("할 일 제목을 적어 주세요.")
        else:
            insert_todo(clean_title, new_due_date)
            st.session_state.selected_day = new_due_date
            align_month(new_due_date)
            st.rerun()

    todos = get_todos()
    left_column, right_column = st.columns([1.55, 1], gap="large")
    with left_column:
        render_calendar(todos, selected_day)
    with right_column:
        render_todo_list(todos, selected_day)

    editing_id = st.session_state.editing_todo_id
    if editing_id is not None:
        editing_todo = next((todo for todo in todos if todo["id"] == editing_id), None)
        if editing_todo is not None:
            show_edit_dialog(editing_todo)

    deleting_id = st.session_state.deleting_todo_id
    if deleting_id is not None:
        deleting_todo = next((todo for todo in todos if todo["id"] == deleting_id), None)
        if deleting_todo is not None:
            show_delete_dialog(deleting_todo)


main()
