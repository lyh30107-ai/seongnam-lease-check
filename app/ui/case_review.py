"""Saved document review. All image data comes from the verified local case bundle."""
import base64
from html import escape
import struct

import streamlit as st

from app.core.agent.models import EXPERT, KST, NEED_INFO, QUICK
from app.core.agent.multilingual import LANGUAGES, GREETINGS
from app.core.agent.saved_cases import DOCUMENTS, image_path
from app.core.agent.review_checks import approval_block, normalized, references, review_token, verdict
from app.ui.revisions import revision_button


def location(row):
    field = f"{row['section']} {row['rank']}번" if row["rank"] else row["row"]
    if row["case_id"] == "CASE-02":
        field += " · " + {"original_name": "최초", "lessor_name": "확정", "correction_event": "정정"}[row["field"]]
    return f"{DOCUMENTS[row['document']]} {row['page']}쪽 · {field}"


def show_image(row, *, full=False):
    content = image_path(row).read_bytes()
    width, height = struct.unpack(">II", content[16:24])
    x0, y0, x1, y1 = row["bbox"]
    # These two saved synthetic strips carry row-level boxes. The inset just zooms
    # the visible name on that strip, without replacing the original evidence box.
    if row["case_id"] == "CASE-02" and not full:
        x0, x1 = (397 / width, 506 / width) if row["document"] == "contract" else (1224 / width, 1313 / width)
        y0, y1 = .13, .81
    # Crop only the viewport. Both image and outline share the original coordinate space.
    left, top, right, bottom = 0, 0, 1, 1
    if not full and x1 - x0 < .8:
        pad = max(.045, (x1 - x0) * .38)
        left, right = max(0, x0 - pad), min(1, x1 + pad)
        margin = max((y1 - y0) * .74, (right - left) * width / height * .1)
        top, bottom = max(0, y0 - margin), min(1, y1 + margin)
    aspect = width * (right - left) / (height * (bottom - top))
    color = "mismatch" if row["status"] != "confirmed" else ""
    encoded = base64.b64encode(content).decode("ascii")
    st.html(f"""
    <div class="source-view {color}" style="aspect-ratio:{aspect}">
      <div style="width:{100 / (right-left)}%; left:{-100 * left / (right-left)}%;
                  top:{-100 * top / (bottom-top)}%">
        <img src="data:image/png;base64,{encoded}" alt="{escape(location(row))}">
        <i style="left:{x0*100}%; top:{y0*100}%; width:{(x1-x0)*100}%; height:{(y1-y0)*100}%"></i>
      </div>
    </div>""")


@st.dialog("원문 확대", width="large")
def enlarged(row):
    st.caption(location(row))
    show_image(row, full=True)


def select_evidence(eid):
    st.session_state.active_evidence = eid


def citation_buttons(ticket, rows, selected, index):
    with st.container(horizontal=True, key=f"refs_{ticket.id}_{index}", gap="xsmall"):
        for row in rows:
            eid = row["evidence_id"]
            st.button(location(row), icon=":material/description:", key=f"cite_{ticket.id}_{index}_{eid}",
                      type="primary" if selected == eid else "secondary",
                      on_click=select_evidence, args=(eid,))


def summary(ticket):
    tone = {QUICK: "normal", NEED_INFO: "missing", EXPERT: "conflict"}[ticket.route]
    priority = " · 우선순위 높음" if ticket.priority else ""
    st.html(f'<div class="case-meta"><div><b>{escape(ticket.case_id)}</b> · {escape(ticket.status)}</div>'
            f'<span class="{tone}">{ticket.route}{priority}</span></div>'
            f'<p class="case-query">{escape(ticket.text)}</p>')
    st.caption(f"분류 · {ticket.category} ({ticket.category_by})" +
               (f"　초안 · {ticket.draft_by}" if ticket.route == QUICK else ""))


def draft_panel(ticket, case, selected):
    summary(ticket)
    if ticket.language:
        st.caption(f"문의·회신 언어 · {LANGUAGES[ticket.language]}")
    records = {r["evidence_id"]: r for r in case["evidence"]}
    if ticket.route == QUICK:
        st.html('<div class="case-section">회신 초안</div>')
        lines = ticket.draft.splitlines()
        reference_lines = references(case)
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            st.html(f'<p class="reply-line">{escape(line)}</p>')
            if ids := reference_lines.get(normalized(line)):
                rows = [records[eid] for eid in ids]
                citation_buttons(ticket, rows, selected, i)
                if ticket.language and ticket.language != "ko":
                    translation = next(s["ko"] for s in case["draft"]["sentences"] if normalized(s["sentence"]) == normalized(line))
                    st.caption("담당자용 한국어 · " + translation)
        if case.get("model_draft"):
            with st.expander("저장된 모델 원문과 검증 결과"):
                reasons = {"unsupported_statement": "근거 문장과 표현 불일치",
                           "missing_required_reference": "필수 인용 누락"}
                st.caption("검사 결과 · " + " / ".join(dict.fromkeys(reasons.get(k, k) for k in case["model_errors"])))
                st.caption("회신에는 검증을 통과한 근거 문장을 사용합니다.")
                for sentence in case["model_draft"]["sentences"]:
                    st.text(sentence["sentence"])
    elif ticket.route == NEED_INFO:
        st.markdown("#### 보완 요청안")
        st.info(ticket.missing[0])
    else:
        st.markdown("#### 검토가 필요한 기재")
        if case.get("language_plan", {}).get("message"):
            st.info(case["language_plan"]["message"])
        for i, row in enumerate(records.values()):
            st.html(f'<p class="reply-line">{escape(row["raw_text"])}</p>')
            citation_buttons(ticket, [row], selected, i)
        with st.expander("전문 검토 인계 메모"):
            st.text(ticket.handoff_note)


def evidence_panel(ticket, case, selected):
    st.subheader("원문 근거", anchor=False)
    rows = case["evidence"]
    if not rows:
        st.info("요청 항목과 연결된 원문이 없습니다.")
        return
    active = next(r for r in rows if r["evidence_id"] == selected)
    st.html(f'<p class="source-title">{escape(location(active))}</p>')
    with st.container(key="source_paper"):
        show_image(active)
        if active["case_id"] != "CASE-01":
            show_image(active, full=True)
        if st.button("원문 확대", width="stretch", icon=":material/zoom_in:", key="expand_row"):
            enlarged(active)
    st.caption({"REAL-01": "마스킹 원문 · 갑구 5·6번만 표시",
                "CASE-02": "가상 문서 · 기명 부분 확대와 전체 행"}.get(ticket.case_id, "가상 문서 · 저장된 원문"))
    comparison_panel(active, case)
    if ticket.case_id == "CASE-02":
        corrected = [s for s in ticket.steps if s.action == "기명 정정"]
        if corrected:
            entries = "".join(f"<div>{escape(entry.note)}</div>" for entry in corrected)
            st.html(f'<div class="name-history"><b>기명 정정 이력</b>{entries}'
                    f'<small>{corrected[0].at.astimezone(KST):%Y.%m.%d %H:%M:%S} KST · 사용자 확정</small></div>')
    with st.expander("근거 ID와 문서 버전"):
        st.text(active["raw_text"])
        st.text(active["evidence_id"])
        st.text(active["doc_version_hash"])


def active_reference(case):
    ids = [r["evidence_id"] for r in case["evidence"]]
    current = st.session_state.get("active_evidence")
    return current if current in ids else next(iter(ids), None)


def comparison_panel(active, case):
    state, pairs, reason = verdict(active, case)
    values = "".join(f'<div><span>{escape(label)}</span><b>{escape(str(value))}</b></div>'
                     for label, value in pairs)
    tone = "warn" if reason else "ok"
    st.html(f'<div class="readings {tone}"><strong>{state}</strong>{values}</div>')
    if active["case_id"] == "CASE-01":
        st.caption("회신의 인용 항목을 선택하면 해당 위치를 강조합니다.")


def approval_controls(ticket, case, act):
    token = review_token(ticket)
    reason = approval_block(ticket, case)
    if ticket.status == "검토 대기":
        if reason and ticket.route != NEED_INFO:
            st.html(f'<div class="review-warning"><b>승인 보류</b>　{escape(reason)}</div>')
        if ticket.route != QUICK:
            action, label = ("이관", "전문 이관 확정") if ticket.route == EXPERT else ("보완 요청", "보완 요청 확정")
            primary, blocked = st.columns([1.4, 1])
            if primary.button(label, type="primary", key="branch_" + token, width="stretch"):
                act(ticket.id, action, expected_version=token)
            blocked.html(f'<button class="review-disabled" type="button" disabled '
                         f'title="{escape(reason)}" aria-label="회신 승인">회신 승인</button>')
            st.caption("담당자가 확정하면 로컬 이력에만 기록됩니다.")
            return
        checked = st.checkbox("원문과 회신 초안을 확인했습니다", key="verified_" + token, disabled=bool(reason))
        blocked = reason or ("" if checked else "원문과 회신 초안을 먼저 확인하세요.")
        if st.button("회신 승인", icon=":material/check:", disabled=bool(blocked), help=blocked or None, type="primary",
                     width="stretch", key="approve_" + token):
            act(ticket.id, "승인", confirmed_version=token if checked else "")
    elif ticket.status == "승인":
        if st.button("모의 발송", icon=":material/send:", disabled=bool(reason), help=reason or "실제 메시지를 발송하지 않습니다.",
                     width="stretch", type="primary", key="send_" + token):
            act(ticket.id, "발송", expected_version=token)
    elif ticket.status == "이관":
        st.success("전문 검토 이관을 확정했습니다. 인계 메모와 담당자 기록을 저장했습니다.")
    elif ticket.status == "보완 요청":
        st.success("보완 요청을 기록했습니다. 이용자에게 실제로 발송하지 않습니다.")
    elif ticket.status == "발송(모의)":
        st.success("모의 발송함에 기록했습니다.")


@st.dialog("회신 초안 편집")
def edit_draft(ticket, case, act):
    greetings = GREETINGS[ticket.language or "ko"]
    st.caption(f"검증된 사실 문장을 한 줄씩 유지하세요. 인사말은 ‘{greetings[0]}’ 또는 ‘{greetings[1]}’를 쓸 수 있습니다.")
    token = review_token(ticket)
    text = st.text_area("회신 내용", ticket.draft, height=200, key="edit_" + token)
    restore = "\n".join(s["sentence"] for s in case["draft"]["sentences"])
    save, reset = st.columns(2)
    if save.button("수정 저장", key="save_" + token, type="primary", width="stretch",
                   disabled=not text.strip() or text.strip() == ticket.draft):
        act(ticket.id, "편집", draft=text, expected_version=token)
    if reset.button("검증 초안 복원", disabled=restore == ticket.draft, width="stretch"):
        act(ticket.id, "편집", draft=restore, expected_version=token)


def management(ticket, case, act):
    token = review_token(ticket)
    revision_button(ticket)
    if ticket.status == "검토 대기" and ticket.route == QUICK:
        edit, transfer = st.columns(2)
        if edit.button("초안 편집", icon=":material/edit:", width="stretch", key="edit_open_" + token):
            edit_draft(ticket, case, act)
        if transfer.button("전문 검토로 이관", width="stretch", key="refer_" + token):
            act(ticket.id, "이관", expected_version=token)
    if ticket.status in ("이관", "보완 요청", "승인"):
        if st.button("다시 열기", width="stretch", key="reopen_" + token):
            act(ticket.id, "다시 열기", expected_version=token)
    with st.expander("검토·정정 이력"):
        for step in reversed(ticket.steps):
            st.caption(f"{step.at.astimezone(KST):%Y.%m.%d %H:%M:%S} KST · {step.actor}")
            st.text(step.action + ("\n" + step.note if step.note else ""))
