"""Navigation and inbox projection for the Streamlit UI and the local sample preview."""
from pathlib import Path

import streamlit as st
from app.core.agent.models import KST, now
from app.core.agent.saved_cases import CASES, load_case

ASSETS = Path(__file__).with_name("assets")
PAGES = ("홈", "문의 검토", "서류 조회", "운영 현황", "처리 절차")


def dashboard_data(tickets, *, page="홈", selected=None, name="담당자", status=0, route=""):
    day = now().date()
    return {
        "name": name,
        "page": page,
        "selected": selected,
        "filter": status,
        "route": route,
        "today": day.isoformat(),
        "date": f"{day.year}년 {day.month}월 {day.day}일 {'월화수목금토일'[day.weekday()]}요일",
        "rows": [
            {"id": t.id, "text": t.text, "category": t.category, "priority": t.priority, "route": t.route,
             "status": t.status, "time": t.received_at.astimezone(KST).isoformat(),
             "attached": bool(t.attachment or t.document_fields or (t.source_version and t.case_id != "CASE-06"))}
            for t in sorted(tickets, key=lambda t: t.received_at, reverse=True)
        ]
    }


_dashboard = st.components.v2.component(
    "lease_dashboard", html='<div class="desk" lang="ko"></div>',
    css=(ASSETS / "desk.css").read_text(encoding="utf-8"),
    js=(ASSETS / "desk.js").read_text(encoding="utf-8") + """
export default function({parentElement, data, setTriggerValue}) {
  const root = parentElement.querySelector('.desk');
  renderDesk(root, data, event => {
    setTriggerValue('navigate', event);
    if (!['settings','language','new','similar'].includes(event.go)) root.scrollIntoView({block:'start'});
  });
}
""")


@st.cache_data(show_spinner=False, ttl=60)
def replay_count():
    count = 0
    for case_id in CASES:
        try:
            case = load_case(case_id)
        except ValueError:
            continue
        if (case.get("classification") or {}).get("method") == "replay":
            count += 1
    return count


def dashboard(tickets, *, live):
    s = st.session_state
    data = dashboard_data(tickets, page=s.get("workspace_view", "홈"), selected=s.get("selected"),
                          name=s.get("reviewer", "담당자"), status=s.get("status_filter", 0), route=s.get("route_filter", ""))
    data.update(query=s.get("queue_search", ""), step=s.get("queue_page", 0))
    if data["page"] == "문의 검토":
        mode = "AI 연결" if live else "규칙 모드"
        data["reviewMode"] = f"{mode} · LLM 저장 응답 {replay_count()}건"
    result = _dashboard(data=data, key="lease_dashboard", on_navigate_change=lambda: None)
    return result.navigate
