import streamlit as st

from app.core.agent.models import QUICK
from app.core.agent.multilingual import LANGUAGES, SAMPLES, SUPPORTED_CASES
from app.core.agent.saved_cases import CASES, load_case
from app.core.agent.similar import search_history
from app.ui.case_review import location


@st.dialog("유사 문의 검색", width="large")
def similar_dialog(tickets, current):
    if current and current.case_id not in CASES:
        st.info("이 티켓에는 유사 문의를 검색할 저장 사례가 연결되어 있지 않습니다.")
        return
    default_id = current.case_id if current else "CASE-01"
    default_language = current.language if current and current.language else "ko"
    left, right = st.columns([2, 1])
    case_id = left.selectbox("검색할 사례", (default_id,) if current else SUPPORTED_CASES,
                             format_func=lambda k: f"{k} · {CASES[k]}", disabled=bool(current),
                             key=f"similar_case_{current.id if current else 'all'}")
    code = right.selectbox("검색 언어", tuple(LANGUAGES), format_func=LANGUAGES.get,
                           index=tuple(LANGUAGES).index(default_language), key="similar_lang")
    try:
        case = load_case(case_id, current.source_version if current else "")
    except ValueError as error:
        st.warning(str(error))
        return
    sample = current.text if current and current.case_id == case_id and code == default_language else (
        case["query"] if code == "ko" else SAMPLES[code][SUPPORTED_CASES.index(case_id)])
    query = st.text_input("확인할 문의", sample, max_chars=500, key=f"similar_text_{case_id}_{code}")
    matches, plan = search_history(case, query, tickets, code)
    if not matches:
        st.info("이 사례의 같은 문서 버전에서 담당자가 승인한 유사 문의가 없습니다.")
        return
    st.markdown("#### 비슷한 문의")
    for row in matches:
        st.text(row["question"])
        st.caption(" · ".join((row["case_id"], row["source"], row["route"])))
    if plan is None:
        st.info("비슷한 문의가 있습니다. 현재 질문의 표현과 조건을 담당자가 확인해 주세요.")
        return
    if plan["route"] == QUICK:
        st.markdown("#### 승인 이력에서 찾은 회신 문장")
        st.caption(f"출처 티켓 · {plan['ticket_id']}")
        sources = {r["evidence_id"]: r for r in case["evidence"]}
        for line in plan["sentences"]:
            st.text(line["sentence"])
            if line["evidence_ids"]:
                st.caption("근거 · " + " / ".join(location(sources[e]) for e in line["evidence_ids"]))
