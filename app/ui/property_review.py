import json
from html import escape

import streamlit as st

from app.core.agent.property_review import APP, DOCS, SAMPLES, comparison, from_structured, pangyo, ticket_documents
from app.core.agent import Inquiry, handle
from app.core.agent.attachments import _filename
from app.core.agent.property_sources import attached_documents, pangyo_ledger, registry_from_tokens, validate_subject, with_supplement
from app.core.lookups import LookupError


def comparison_table(documents):
    rows = comparison(documents)
    if not rows:
        st.info("저장된 원문에 주소·기명자·건물 용도를 대조할 항목이 없습니다.")
        return
    cols = ("항목", *DOCS, "대조 결과")
    headings = "".join(f"<th>{col}</th>" for col in cols)
    body = []
    for row in rows:
        cells = "".join(f"<td>{escape(row[col])}</td>" for col in cols[:-1])
        state = {"일치": "ok", "불일치": "warn", "단일 출처": "one"}[row["대조 결과"]]
        body.append(f'<tr>{cells}<td><span class="comparison-{state}">{row["대조 결과"]}</span></td></tr>')
    st.html(f'<div class="property-table"><table><thead><tr>{headings}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def show_property_review():
    options = ["가상로 12 · 서류 3종", "판교원마을 918동 · 저장 표제부", "서류 묶음 열기"]
    selected = st.radio("대조할 자료", options, horizontal=True, key="property_bundle")
    try:
        if selected == options[0]:
            documents = from_structured(json.loads((APP.parent / "tests/fixtures/sample_case.json").read_text()))
            caption = "저장된 가상 문서 3종 · 계약서의 도로명은 건축물대장과, 지번은 등기부와 대조합니다."
        elif selected == options[1]:
            documents = pangyo()
            caption = "소재지 견본 PDF 1쪽과 건축HUB 저장 조회 화면의 918동 행을 대조합니다."
        else:
            upload = st.file_uploader("같은 물건의 contract · registry · ledger가 담긴 JSON", type="json", key="property_json")
            if not upload:
                return
            if upload.size > 2_000_000:
                raise ValueError("2 MB 이하의 서류 묶음을 선택하세요.")
            _filename(upload.getvalue(), upload.name)
            documents = from_structured(json.loads(upload.getvalue()))
            caption = "현재 세션에서 연 서류 묶음"
        st.caption(caption)
        comparison_table(documents)
        missing = [doc for doc in DOCS if doc not in documents]
        if missing:
            st.info("추가 자료가 필요한 문서 · " + ", ".join(missing))
        if selected == options[1]:
            with st.expander("저장된 표제부 조회 화면"):
                st.image(str(SAMPLES / "pangyo-ledger-row.jpg"), width="stretch")
    except (LookupError, OSError, ValueError, RecursionError) as error:
        st.error(f"자료를 열 수 없습니다. {error}")


def attached_comparison(case):
    with st.expander("이 문의의 서류 간 대조"):
        documents = ticket_documents(case)
        comparison_table(documents)
        if "건축물대장" not in documents:
            st.caption("이 문의에 연결된 건축물대장이 없습니다.")


def show_ticket_documents(ticket, store, actor="담당자"):
    from app.core.agent.review_checks import review_token

    attachment = ticket.attachment
    if attachment is None:
        return
    st.markdown("##### 같은 문의의 서류 대조")
    documents = attached_documents(attachment)
    comparison_table(documents)
    missing = [doc for doc in DOCS if doc not in documents]
    if missing:
        st.caption("추가 자료가 필요한 문서 · " + ", ".join(missing))
    for supplement in attachment.get("supplements", []):
        with st.expander(supplement["source"]):
            st.text(supplement["filename"] + " · SHA-256 " + supplement["doc_version_hash"])
            if supplement["doc_version_hash"] == pangyo_ledger()["doc_version_hash"]:
                st.image(str(SAMPLES / "pangyo-ledger-row.jpg"), width="stretch")
            st.table([{"필드": e["field"], "원문": e["raw_text"], "원문 위치": f"{e['page']}쪽 {e['line']}행"}
                      for e in supplement["evidence"]], hide_index=True)
    if ticket.status == "발송(모의)" or not missing:
        return
    version = review_token(ticket)
    def supplement_ticket(extra):
        bundle = with_supplement(attachment, extra)
        new = handle(Inquiry(ticket.text, case_id=ticket.case_id, attachment=bundle), use_model=False)
        store.supplement(ticket.id, new, expected_version=version, actor=actor)
        st.rerun()

    with st.expander("보완 서류 연결", expanded=not attachment.get("supplements")):
        if "건축물대장" in missing:
            ledger = pangyo_ledger()
            try:
                validate_subject(attachment, ledger)
            except ValueError:
                st.caption("이 목적물과 연결되는 저장 표제부가 없습니다.")
            else:
                st.caption("건축HUB 저장 화면 · 판교원마을 918동 · 공동주택")
                if st.button("918동 저장 표제부 연결·재점검", key=f"add-ledger-{ticket.id}-{version}"):
                    try:
                        supplement_ticket(ledger)
                    except ValueError as error:
                        st.error(str(error))
        if "등기부" in missing:
            upload = st.file_uploader("보완할 등기부 표제부의 저장 OCR (tokens.json)", type="json",
                                      key=f"add-registry-{ticket.id}")
            if upload:
                try:
                    registry = registry_from_tokens(upload.getvalue(), upload.name)
                    validate_subject(attachment, registry)
                    st.caption("표제부의 소재지만 대조합니다. 갑구·을구 판독은 별도로 필요합니다.")
                    if st.button("등기부 표제부 연결·재점검", key=f"confirm-registry-{ticket.id}-{version}"):
                        supplement_ticket(registry)
                except (LookupError, ValueError) as error:
                    st.error(str(error))
