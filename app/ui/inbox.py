"""임대차 문의 검토함. 실행: streamlit run app/ui/inbox.py

문의가 들어오면 에이전트가 분류하고 회신 초안과 근거를 준비해 담당자에게 넘긴다.
담당자는 이 화면에서 초안을 고치고 승인한다. 승인하지 않은 회신은 발송 상태가 되지 않으며, 발송도 실제로 보내지 않고 발송함에 쌓기만 한다.
"""
from __future__ import annotations

import base64
from dataclasses import asdict
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from app.core.agent import Inquiry, Store, handle  # noqa: E402
from app.core.agent.models import AI, EXPERT, KST, NEED_INFO, QUICK, RULE  # noqa: E402
from app.core.agent.attachments import attachment_from_tokens
from app.core.agent.review_checks import review_token
from app.core.lookups import MAX_OCR_BYTES, LookupError
from app.core.agent.store import ACTIONS  # noqa: E402
from app.core.agent.saved_cases import CASES, load_case, make_ticket  # noqa: E402
from app.ui.case_review import active_reference, approval_controls, draft_panel, evidence_panel, management  # noqa: E402
from app.core.rag.answer import CHAT_MODEL  # noqa: E402
from app.core.rag.index import get_kb  # noqa: E402
from app.core.rules.models import CheckInput  # noqa: E402
from app.ui.lookups import PREPARED_DOCUMENT, show_lookups  # noqa: E402
from app.ui.property_review import attached_comparison, comparison_table, show_ticket_documents  # noqa: E402
from app.core.agent.property_review import from_structured  # noqa: E402
from app.ui.revisions import revision_button  # noqa: E402
from app.ui.operations import show_evaluation, show_performance  # noqa: E402
from app.core.agent.multilingual import display_case  # noqa: E402
from app.ui.languages import language_intake  # noqa: E402
from app.ui.similar import similar_dialog  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
ASSETS = ROOT / "app" / "ui" / "assets"
DB_PATH = Path(os.environ.get("LEASE_INBOX_DB", ROOT / "app" / "data" / "inbox.sqlite"))
CASE_LABEL = "가상 사례"
NO_CASE, WITH_CASE = "서류 없음", "가상 사례 서류(계약서·등기부·건축물대장·광고)"
OCR_FILE = "저장된 OCR 파일 첨부"
FIELD_LABELS = {"contract.address.road": "도로명주소", "contract.address.lot": "지번주소",
                "contract.address.dong": "동", "contract.address.ho": "호",
                "document.complex_name": "단지명"}
ROUTE_COLOR = {QUICK: "green", NEED_INFO: "orange", EXPERT: "red"}
ACTOR_COLOR = {AI: "violet", RULE: "blue"}          # 그 밖의 이름은 담당자
STATUS_HELP = {"검토 대기": "담당자가 아직 처리하지 않은 건", "승인": "담당자가 승인함. 발송 전",
               "발송(모의)": "발송함에 들어감(실제로 보내지 않음)", "보완 요청": "이용자에게 자료를 더 요청함",
               "이관": "전문 상담 창구로 넘김"}

st.set_page_config(page_title="임대차 문의 검토함", page_icon=":material/apartment:",
                   layout="wide", initial_sidebar_state="collapsed")


# ── 한 번만 만드는 것들 ──────────────────────────────────────────────
@st.cache_resource
def store() -> Store:
    return Store(DB_PATH)


@st.cache_resource
def model_tools():
    """(OpenAI 클라이언트, 임베딩 질의 함수). 키가 없으면 (None, None)이고 규칙만으로 처리한다."""
    if os.getenv("LEASE_OFFLINE") == "1":
        return None, None
    try:
        from app.core.rag.embedding import make_embed_query, openai_client
        client = openai_client()
    except (RuntimeError, ImportError):
        return None, None
    try:
        return client, make_embed_query(client)
    except Exception:  # 임베딩 색인이 없으면 낱말 검색만 쓴다
        return client, None


@st.cache_data
def sample_inquiries() -> list[dict]:
    path = FIXTURES / "inquiries.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def sample_case() -> CheckInput:
    data = json.loads((FIXTURES / "sample_case.json").read_text(encoding="utf-8"))
    data.pop("_comment", None)
    return CheckInput.from_dict(data)


def process(text: str, with_case: bool = False, attachment: dict | None = None):
    if attachment is not None:
        return handle(Inquiry(text, attachment=attachment), use_model=False)
    client, embed_query = model_tools()
    inquiry = Inquiry(text, sample_case() if with_case else None, CASE_LABEL if with_case else None)
    ticket = handle(inquiry, client=client, embed_query=embed_query, use_model=client is not None)
    if inquiry.case:
        ticket.document_fields = from_structured(asdict(inquiry.case))
    return ticket


def badge(label: str, color: str) -> str:
    return f":{color}-badge[{label}]"


def who(actor: str) -> str:
    return badge(actor, ACTOR_COLOR.get(actor, "green"))


# ── 문의 접수(왼쪽) ──────────────────────────────────────────────────
def pick_sample() -> None:
    row = st.session_state.get("sample")
    if row:
        st.session_state["text"] = row["text"]
        st.session_state["attach"] = WITH_CASE if row["case"] else NO_CASE


def open_saved(case_id):
    try:
        st.session_state.selected = store().open_case(case_id).id
    except ValueError as error:
        st.session_state.pop("selected", None)
        st.session_state.flash = str(error)


def intake() -> None:
    st.subheader("저장 사례")
    for case_id, title in CASES.items():
        active = st.session_state.get("selected") == f"LOCAL-{case_id}"
        st.button(f"{case_id} · {title}", key=f"saved_{case_id}", width="stretch",
                  type="primary" if active else "secondary", on_click=open_saved, args=(case_id,))
    with st.expander("새 문의 접수", expanded=st.session_state.get("attach") == PREPARED_DOCUMENT):
        new_inquiry()
    if st.button("다국어 문의 접수", key="language_intake", icon=":material/translate:", width="stretch"):
        language_intake(store())
    if st.button("유사 문의 검색", key="similar_history", icon=":material/search:", width="stretch"):
        tickets = store().list()
        current = next((t for t in tickets if t.id == st.session_state.get("selected")), None)
        similar_dialog(tickets, current)
    ticket_list()


def new_inquiry():
    if st.session_state.pop("clear_submitted_attachment", False):
        st.session_state.pop("prepared_document", None)
        st.session_state["attach"] = NO_CASE
        st.session_state["sample"] = None
        st.session_state["text"] = ""
    st.selectbox("시연 문의 불러오기", sample_inquiries(), index=None, key="sample", on_change=pick_sample,
                 format_func=lambda r: r["text"], placeholder="예시 문의를 선택하세요")
    st.text_area("이용자 문의", key="text", height=120, placeholder="예: 확정일자는 어디 가서 받는 거예요?")
    options = [NO_CASE, OCR_FILE, WITH_CASE]
    if st.session_state.get("prepared_document") is not None:
        options.append(PREPARED_DOCUMENT)
    source = st.radio("함께 접수된 서류", options, key="attach")
    attachment = None
    if source == PREPARED_DOCUMENT:
        attachment = st.session_state.prepared_document
    elif source == OCR_FILE:
        upload = st.file_uploader("임대 목적물 표시를 읽은 tokens.json", type="json", key="ticket_tokens")
        if upload is not None:
            try:
                if upload.size > MAX_OCR_BYTES:
                    raise LookupError("50 MB 이하의 파일을 선택해 주세요.")
                attachment = attachment_from_tokens(upload.getvalue(), upload.name)
            except LookupError as error:
                st.error(str(error))
    if attachment is not None:
        st.text(attachment["filename"])
        st.caption("계약서의 임대 목적물 표시로 접수합니다. 저장된 판독값으로 로컬에서 처리합니다.")
    if st.button("문의 접수", type="primary", width="stretch",
                 disabled=source in (OCR_FILE, PREPARED_DOCUMENT) and attachment is None):
        text = st.session_state.get("text", "").strip()
        if not text:
            st.warning("문의 내용을 적어 주세요.")
        else:
            with st.spinner("분류하고 근거를 찾아 초안을 준비하는 중…"):
                ticket = process(text, source == WITH_CASE, attachment=attachment)
            store().save(ticket)
            st.session_state["selected"] = ticket.id
            if attachment is not None:
                st.session_state.clear_submitted_attachment = True
            st.rerun()


def ticket_list():
    tickets = [t for t in store().list() if not t.source_version or t.id != f"LOCAL-{t.case_id}"]
    if not tickets:
        return
    st.subheader("접수된 문의")
    waiting = [t for t in tickets if t.status == "검토 대기"]
    done = [t for t in tickets if t.status != "검토 대기"]
    for group, title in ((waiting, None), (done, "처리한 문의")):
        if title and group:
            st.caption(title)
        for t in group:
            with st.container(border=True):
                marks = ([badge("먼저 확인", "red")] if t.priority else []) + [badge(t.route, ROUTE_COLOR[t.route])]
                if t.status != "검토 대기":
                    marks.append(badge(t.status, "gray"))
                st.markdown(" ".join(marks))
                label = t.text if len(t.text) <= 60 else t.text[:60] + "…"
                if st.session_state.get("selected") == t.id:
                    label = "▶ " + label
                if st.button(label, key=f"open-{t.id}", width="stretch"):
                    st.session_state["selected"] = t.id
                    st.rerun()


# ── 담당자 검토(오른쪽) ──────────────────────────────────────────────
def act(ticket_id: str, action: str, **kwargs) -> None:
    try:
        store().act(ticket_id, action, actor=st.session_state.get("reviewer") or "담당자", **kwargs)
    except ValueError as error:
        st.session_state["flash"] = str(error)
    st.rerun()


def attachment_review(t) -> None:
    document = t.attachment
    st.markdown("##### 티켓에 연결된 서류")
    st.text(document["filename"])
    st.caption(f"{document['source']} · SHA-256 {document['doc_version_hash'][:12]}")
    evidence = document["evidence"]
    if evidence:
        items = []
        for e in evidence:
            line = str(e["line"])
            if e.get("end_line", e["line"]) != e["line"]:
                line += f"~{e['end_line']}"
            item = {"원문 항목": FIELD_LABELS.get(e["field"], e["field"]), "판독값": e["value"],
                    "출처": f"{e['page']}쪽 {line}행"}
            if e["status"] in ("conflict", "unlinked"):
                item["확인 사항"] = "후보 충돌" if e["status"] == "conflict" else "소재지와 연결되지 않음"
            items.append(item)
        st.table(items, hide_index=True)
    for warning in document.get("warnings", []):
        st.warning(warning)
    if not t.findings:
        st.caption("계약 점검 요청으로 접수하면 R1~R10을 실행합니다.")
        return
    st.markdown("##### R1~R10 점검")
    address_result = next(f for f in t.findings if f["rule"] == "R2")
    address = address_result.get("values", {}).get("계약서", {})
    if address:
        address_text = " · ".join(filter(None, (address.get("road"), address.get("lot"), address.get("dong"), address.get("ho"))))
        st.markdown("**R2에 전달된 계약서 주소**")
        st.text(address_text)
    st.table([{"규칙": f["rule"], "점검 항목": f["title"], "결과": f["status"], "판정 근거": f["summary"]}
              for f in sorted(t.findings, key=lambda f: int(f["rule"][1:]))], hide_index=True)
    with st.expander("서류 버전·원문 좌표·규칙 입력 상세"):
        st.json({"서류": document, "점검 결과": t.findings}, expanded=False)


def review(right) -> None:
    selected = st.session_state.get("selected")
    try:
        t = store().get(selected) if selected else None
    except KeyError:
        t = None
    if st.session_state.get("flash"):
        st.error(st.session_state.pop("flash"))
    if t and t.source_version:
        try:
            case = load_case(t.case_id, t.source_version)
        except ValueError as exc:
            st.error(str(exc))
            version = review_token(t)
            if st.button("근거 다시 불러오기", key=f"reload-{version}", disabled=t.status == "발송(모의)"):
                try:
                    store().reprocess(t.id, make_ticket(t.case_id), st.session_state.get("reviewer") or "담당자",
                                      expected_version=version)
                    st.rerun()
                except ValueError as error:
                    st.error(str(error))
            return
        view = display_case(t, case)
        current = active_reference(view)
        draft_panel(t, view, current)
        approval_controls(t, case, act)
        management(t, view, act)
        with right.container(border=True, key="review_evidence"):
            evidence_panel(t, view, current)
            attached_comparison(view)
        return
    st.subheader("담당자 검토")
    if t is None:
        with right.container(border=True, key="review_evidence"):
            st.subheader("원문 근거")
            st.caption("저장 사례의 인용을 선택하면 해당 문서 위치를 표시합니다.")
        st.html('<div class="work-empty"><span class="paper-icon" aria-hidden="true"></span>'
                '<strong>검토할 문의를 선택하세요</strong>'
                '<p>접수된 문의를 열면 회신 초안과 인용 근거가 여기에 표시됩니다.</p></div>')
        return
    st.markdown(f"**{t.text}**")
    st.caption(f"{t.id}" + (f" · {t.case_id}" if t.case_id else "") + f" · {t.received_at.astimezone(KST):%Y-%m-%d %H:%M} 접수(한국 시간)"
               f" · 상태: {t.status} — {STATUS_HELP.get(t.status, '')}")
    st.markdown(f"분류 {who(t.category_by)} **{t.category}** — {t.category_reason}")
    box = {QUICK: st.success, NEED_INFO: st.warning, EXPERT: st.error}[t.route]
    box(f"**{t.route}** (규칙이 배정)\n\n" + "\n".join(f"- {r}" for r in t.route_reasons))

    if t.attachment:
        with right.container(border=True, key="review_evidence"):
            show_ticket_documents(t, store(), actor=st.session_state.get("reviewer") or "담당자")
        view = st.segmented_control("검토 보기", ["첨부·점검", "회신·처리"], default="첨부·점검",
                                    key=f"review-view-{t.id}", selection_mode="single", label_visibility="collapsed")
        if view != "회신·처리":
            attachment_review(t)
            return
    token = review_token(t)
    st.markdown(f"##### 회신 초안 &nbsp; {who(AI if t.draft_by.startswith(AI) else RULE)}"
                + (" " + badge("담당자 수정", "green") if "담당자 수정" in t.draft_by else ""))
    st.caption("초안을 쓴 주체가 '규칙'이면 정해 둔 틀에 값을 넣은 글이고, 'AI'이면 모델이 자료를 읽고 쓴 글입니다.")
    editable = t.status == "검토 대기"
    draft = st.text_area("회신 초안", t.draft, height=260, disabled=not editable, label_visibility="collapsed",
                         key=f"draft-{t.id}-{len(t.steps)}")
    if t.problems:
        st.warning("자동 검사에 걸린 내용\n\n" + "\n".join(f"- {p}" for p in t.problems))
    elif not t.draft.strip():
        st.warning("초안이 없습니다. 담당자가 원문을 보고 직접 작성해야 합니다.")
    else:
        st.caption("자동 검사(인용 출처, 숫자, 전화번호, '안전·위험' 같은 단정 표현)에 걸린 내용이 없습니다. "
                   "내용이 맞는지는 이 검사로 알 수 없으므로 아래 근거와 대조해 주세요.")

    def allowed(action: str) -> bool:
        return t.status in ACTIONS[action][1]

    confirmed = st.checkbox("현재 초안과 근거를 대조했습니다", disabled=not editable or bool(t.approval_blocker),
                            key=f"confirm-{t.id}-{token}")
    cols = st.columns(4)
    if cols[0].button("고친 글 저장", key=f"edit-{token}", disabled=not editable or draft.strip() == t.draft.strip(), width="stretch"):
        act(t.id, "편집", draft=draft, expected_version=token)
    if cols[1].button("승인", key=f"approve-{token}", type="primary",
                      disabled=bool(t.approval_blocker) or not allowed("승인") or draft.strip() != t.draft.strip() or not confirmed,
                      width="stretch", help=t.approval_blocker or "현재 초안과 근거를 확인해야 승인할 수 있습니다."):
        act(t.id, "승인", expected_version=token, confirmed_version=token)
    if cols[2].button("모의 발송", key=f"send-{token}", disabled=not allowed("발송"), width="stretch", help="승인 후 모의 발송함에 기록합니다."):
        act(t.id, "발송", expected_version=token)
    if cols[3].button("다시 열기", key=f"reopen-{token}", disabled=not allowed("다시 열기"), width="stretch"):
        act(t.id, "다시 열기", expected_version=token)
    cols = st.columns(4)
    if cols[0].button("보완 요청", key=f"request-info-{token}", disabled=not allowed("보완 요청"), width="stretch"):
        act(t.id, "보완 요청", note="; ".join(t.missing), expected_version=token)
    if cols[1].button("이관", key=f"refer-{token}", disabled=not allowed("이관"), width="stretch"):
        act(t.id, "이관", expected_version=token)
    if cols[2].button("재처리", key=f"reprocess-{token}", disabled=t.status == "발송(모의)", width="stretch",
                      help="같은 문의를 처음부터 다시 처리합니다."):
        with st.spinner("다시 처리하는 중…"):
            new = process(t.text, t.case_id == CASE_LABEL, attachment=t.attachment)
        try:
            store().reprocess(t.id, new, actor=st.session_state.get("reviewer") or "담당자", expected_version=token)
        except ValueError as error:
            st.session_state.flash = str(error)
        st.rerun()

    if not t.attachment:
        with right.container(border=True, key="review_evidence"):
            st.subheader("검토 근거")
            show_references(t)
    show_history(t)


def show_references(t):
    if t.document_fields:
        with st.expander("접수 서류 간 대조", expanded=True):
            comparison_table(t.document_fields)
    if t.missing:
        st.markdown("##### 더 받아야 할 자료")
        st.markdown("\n".join(f"- {m}" for m in t.missing))
    if t.facts:
        st.markdown(f"##### 서류에서 읽은 값 &nbsp; {who(RULE)}")
        st.markdown("\n".join(f"- {f}" for f in t.facts))
        st.caption("서류 판독 결과로 받은 값입니다. 이 화면에는 원본 이미지가 연결되어 있지 않으므로 승인 전에 원본과 대조해 주세요.")
    if t.findings:
        st.markdown(f"##### 점검 결과 &nbsp; {who(RULE)}")
        st.dataframe([{"규칙": f["rule"], "항목": f["title"], "결과": f["status"], "내용": f["summary"]} for f in t.findings],
                     hide_index=True, width="stretch")
    if t.citations:
        st.markdown("##### 근거")
        kb = get_kb()
        for c in t.citations:
            chunk = kb.by_id.get(c["id"])
            with st.expander(f"[{c['tier']}] {c['label']}"):
                st.text(chunk.text if chunk else "지식베이스에서 이 조각을 찾지 못했습니다.")
                if chunk and chunk.url:
                    st.caption(chunk.url)
    if t.contacts:
        st.markdown("##### 함께 안내할 창구")
        st.markdown("\n".join(f"- {c}" for c in t.contacts))

def show_history(t):
    revision_button(t)
    st.markdown("##### 검토 이력")
    st.caption("시각은 한국 시간입니다. 각 단계 옆에 그 일을 한 주체를 적었습니다.")
    for n, s in enumerate(t.steps, 1):
        st.markdown(f"{n}. `{s.at.astimezone(KST):%H:%M:%S}` {who(s.actor)} **{s.action}**" + (f" — {s.note}" if s.note else ""))


# ── 운영 현황 ────────────────────────────────────────────────────────
def operations() -> None:
    performance, evaluation, queue = st.tabs(["처리 성과", "저장 평가", "운영 목록"])
    with performance:
        show_performance(store().list())
    with evaluation:
        show_evaluation()
    with queue:
        operations_queue()


def operations_queue() -> None:
    summary = store().summary()
    with st.expander("전문 검토 목록 · 이관 확정 " + str(summary["status"].get("이관", 0)) + "건"):
        for t in store().list():
            if t.route == EXPERT or t.status == "이관":
                st.text(f"{t.case_id or t.id} · {t.status} · {t.text}")
                st.caption(t.handoff_note or " / ".join(t.route_reasons))
                st.button("검토함에서 열기", key="route_" + t.id, on_click=select_ticket, args=(t.id,))
    left, right = st.columns(2)
    left.markdown("##### 문의 종류별")
    left.dataframe([{"종류": k, "건수": v} for k, v in summary["category"].items()], hide_index=True, width="stretch")
    right.markdown("##### 배정별")
    right.dataframe([{"배정": k, "건수": v} for k, v in summary["route"].items()], hide_index=True, width="stretch")

    st.markdown("##### 모의 발송함")
    outbox = store().outbox()
    if not outbox:
        st.caption("0건. 담당자가 승인하고 발송을 누른 회신만 여기에 쌓입니다.")
    for t in outbox:
        with st.expander(f"{t.id} · {t.text[:50]}"):
            st.text(t.draft)
            if t.contacts:
                st.markdown("\n".join(f"- {c}" for c in t.contacts))

    st.markdown("##### 지식베이스 보완 후보")
    gaps = store().knowledge_gaps()
    st.caption("자료에서 답할 근거를 찾지 못한 문의입니다. 어떤 자료를 더 넣을지 정할 때 봅니다.")
    st.markdown("\n".join(f"- {g}" for g in gaps) if gaps else "없음")


def roles() -> None:
    st.markdown("""
| 단계 | 들어오는 정보 | 누가 | 하는 일 |
|---|---|---|---|
| 접수 | 이용자 문의 글, 함께 올린 서류에서 읽은 값 | 규칙 | 접수 시각과 서류 유무를 기록 |
| 분류 | 문의 글 | **AI** | 제도 질문 / 계약 점검 요청 / 서류 내용 확인 / 피해·긴급 / 범위 밖 중 하나로 나누고 이유를 한 문장으로 적음 |
| 분류 보정 | 문의 글 | 규칙 | '경매', '사기', '연락이 안 돼요' 같은 낱말이 있으면 AI 분류와 상관없이 먼저 확인할 건으로 표시. AI를 못 쓰면 낱말 규칙으로 분류 |
| 근거 조회 | 지식베이스(법령·가이드·사례 372조각), 서류에서 읽은 값 | 규칙 | 관련 자료 검색, 점검 규칙 R1~R10 계산 |
| 초안 작성 | 찾은 자료 | 제도 질문은 **AI**, 나머지는 규칙(틀) | 제도 질문만 AI가 자료를 읽고 글을 씀. 금액·점검 결과는 계산한 값을 틀에 넣음 |
| 초안 검사 | AI가 쓴 글 | 규칙 | 인용한 자료가 실제로 찾은 자료인지, 숫자·전화번호가 자료에 있는지, '안전·위험' 같은 단정이 없는지 확인. 걸리면 AI 글을 버리고 자료만 붙임 |
| 배정 | 위 결과 전체 | 규칙 | 일반 회신 검토 / 자료 보완 / 전문 검토 중 하나로 넘기고 이유를 문장으로 적음 |
| 검토·승인·발송 | 초안, 근거, 이력 | **담당자** | 초안을 고치고 승인. 승인하지 않은 글은 발송할 수 없음 |

- AI가 하는 일은 **문의를 읽고 나누는 것**과 **자료를 읽고 풀어 쓰는 것** 두 가지입니다. 금액 계산과 '누구에게 넘길지'는 AI가 정하지 않습니다.
- 확신도 같은 숫자는 보여 주지 않습니다. 모델이 내놓는 숫자는 맞을 가능성을 뜻하지 않기 때문에, 넘긴 이유를 문장으로 적습니다.
- 발송은 실제로 이루어지지 않습니다. 발송함에 쌓기만 합니다.
""")


def workspace_settings(client, embed_query) -> None:
    with st.popover("검토함 설정", icon=":material/tune:"):
        st.text_input("담당자 이름", "담당자", key="reviewer", help="검토 이력에 처리한 사람으로 기록됩니다.")
        if client is None:
            st.caption("문의 분류 방식 · 규칙")
        else:
            st.caption(f"문의 분류·초안 · {CHAT_MODEL}" + (" · 의미 검색 사용" if embed_query else ""))
        st.divider()
        st.markdown("#### 시연 데이터")
        if st.button("예시 문의 14건 접수", help="AI가 연결되어 있으면 모델을 14번 넘게 부릅니다."):
            rows = sample_inquiries()
            bar = st.progress(0.0, "처리하는 중…")
            for n, row in enumerate(rows, 1):
                store().save(process(row["text"], row["case"]))
                bar.progress(n / len(rows), f"{n}/{len(rows)}")
            st.rerun()
        if st.button("검토함 비우기"):
            store().clear()
            st.session_state.pop("selected", None)
            st.rerun()
        st.caption("예시 문의에는 가상 서류를 사용합니다.")


def select_ticket(ticket_id):
    st.session_state.selected = ticket_id
    open_workspace("문의 검토")


def open_workspace(tab: str) -> None:
    st.session_state.workspace_view = tab


def show_feature_tour() -> None:
    # 시연은 번들에 포함된 가상 계약서만 사용한다. 접수 내용이나 업로드 파일을 삽입하지 않는다.
    template = (ASSETS / "tour.html").read_text(encoding="utf-8")
    page = base64.b64encode((ASSETS / "CASE-01-contract.png").read_bytes()).decode("ascii")
    st.html(ASSETS / "tour.css")
    st.html(template.replace("__CASE_PAGE__", page), unsafe_allow_javascript=True)


def workspace_heading(title: str, instruction: str, style: str) -> None:
    st.html(f'<header class="work-hero work-hero-{style}"><div><h2>{title}</h2>'
            f'<p>{instruction}</p></div><span class="work-emblem" aria-hidden="true">'
            '<i class="paper-icon"></i></span></header>')


def show_home(status: dict) -> None:
    with st.container(key="lease_hero"):
        intro, photo = st.columns([1.15, 1], gap="small", vertical_alignment="center")
        with intro.container(key="home_intro"):
            st.html('<h1 class="home-title">임대차 문의<br><span>검토함</span></h1>')
            st.html('<p class="home-description">AI가 분류한 문의와 회신 초안을<br>계약서 원문과 함께 검토하세요.</p>')
            with st.container(horizontal=True, key="home_actions"):
                st.button("문의 검토하기", type="primary", icon=":material/arrow_forward:",
                          on_click=open_workspace, args=("문의 검토",))
                st.button("처리 절차 보기", on_click=open_workspace, args=("처리 절차",))
        with photo.container(key="home_photo"):
            st.image(str(ASSETS / "apartment-facade.webp"), width="stretch")
            st.html('<a class="tour-link" href="#lease-features" target="_self">'
                    '<span><small>문의 처리 예시 보기</small>“임대차보증금 항목 하나만 알려 주세요.”</span>'
                    '<i aria-hidden="true">↓</i></a>')
    show_feature_tour()
    with st.container(horizontal=True, vertical_alignment="center", key="home_shortcuts"):
        st.subheader("문의 처리 현황", anchor="lease-status")
        st.button("문의 검토 열기", key="tour_open_review", on_click=open_workspace,
                  args=("문의 검토",), type="primary")
        st.button("운영 현황 열기", key="tour_open_operations", on_click=open_workspace,
                  args=("운영 현황",))
    with st.container(key="home_stats"):
        for col, label in zip(st.columns(3), ("검토 대기", "보완 요청", "이관")):
            col.metric("전문 검토 이관" if label == "이관" else label, f"{status.get(label, 0):,}건")
    st.html('<p class="photo-credit">사진 · <a href="https://www.pexels.com/photo/facade-of-geometric-residential-building-under-blue-sky-5894319/" '
            'target="_blank" rel="noopener noreferrer">Jacek Jan Skorupski / Pexels</a></p>')


# ── 화면 ─────────────────────────────────────────────────────────────
def main() -> None:
    client, embed_query = model_tools()
    st.html(ASSETS / "workspace.css")
    st.html(ASSETS / "case_review.css")
    st.html('<div class="lease-wordmark"><span aria-hidden="true"></span>성남 임대차</div>')

    home, tab_review, tab_lookup, tab_ops, tab_roles = st.tabs(
        ["홈", "문의 검토", "서류 조회", "운영 현황", "처리 절차"], key="workspace_view", on_change="rerun"
    )
    if home.open:
        with home:
            show_home(store().summary()["status"])
    with tab_review:
        mode = "규칙 모드" if client is None else "저장 사례"
        st.html(f'<div class="review-head"><h2>문의 검토</h2>'
                f'<span>{mode} · LLM 저장 응답 {len(CASES)}건</span></div>')
        left, middle, right = st.columns([1.07, 1.7, 1.43], gap="small")
        with left.container(border=True, key="review_intake"):
            intake()
        with middle.container(border=True, key="review_desk"):
            review(right)
    with tab_lookup:
        workspace_heading("서류 조회", "문서나 주소로 건물을 찾아 원본과 표제부를 대조하세요.", "documents")
        show_lookups()
    with tab_ops:
        st.header("운영 현황")
        workspace_settings(client, embed_query)
        operations()
    with tab_roles:
        st.header("처리 절차")
        roles()


main()
