import streamlit as st

from app.core.agent.multilingual import LANGUAGES, SAMPLES, SUPPORTED_CASES, new_ticket
from app.core.agent.saved_cases import CASES, load_case


@st.dialog("다국어 문의 접수", width="large")
def language_intake(store):
    case_col, lang_col = st.columns(2)
    case_id = case_col.selectbox("문의에 연결할 서류", SUPPORTED_CASES,
                                 format_func=lambda key: f"{key} · {CASES[key]}", key="lang_case")
    code = lang_col.selectbox("문의·회신 언어", tuple(LANGUAGES), index=1,
                              format_func=LANGUAGES.get, key="lang_code")
    st.caption("저장 사례의 보증금·계약금, 임대인 이름 정정, 말소 대상과 존속 금액을 확인합니다. "
               "선택한 언어의 예시처럼 질문하면 원문 근거와 한국어 대조문을 함께 검토할 수 있습니다.")
    example = SAMPLES[code][SUPPORTED_CASES.index(case_id)]
    question = st.text_area("문의 원문", value=example, max_chars=500, height=110, key=f"lang_text_{case_id}_{code}")
    if st.button("검토함에 접수", type="primary", disabled=not question.strip()):
        ticket = new_ticket(load_case(case_id), question, code)
        store.save(ticket)
        st.session_state.selected = ticket.id
        st.session_state.workspace_view = "문의 검토"
        st.rerun()
