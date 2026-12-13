import json
from collections import Counter
from html import escape
from datetime import timedelta
from statistics import median

import streamlit as st

from app.core.agent.models import KST, now
from app.core.agent.saved_cases import APP


def cohort_metrics(tickets, days=None, as_of=None):
    today = (as_of or now()).astimezone(KST).date()
    start = today - timedelta(days=days-1) if days else None
    cohort = [t for t in tickets if start is None or start <= t.received_at.astimezone(KST).date() <= today]
    edits = sum(any(s.action == "편집" for s in t.steps) for t in cohort)
    durations = []
    for t in cohort:
        decisions = [s.at for s in t.steps if s.action in ("승인", "보완 요청", "이관") and s.at >= t.received_at]
        if decisions:
            durations.append((min(decisions) - t.received_at).total_seconds() / 60)
    return {"count": len(cohort), "routes": Counter(t.route for t in cohort),
            "states": Counter(t.status for t in cohort), "edited": edits, "decided": len(durations),
            "minutes": median(durations) if durations else None}


def show_performance(tickets):
    period = st.radio("접수 기간 (한국 시간)", ["전체", "최근 7일", "오늘"], horizontal=True, key="performance_period")
    m = cohort_metrics(tickets, {"전체": None, "오늘": 1, "최근 7일": 7}[period])
    first, second, third, fourth = st.columns(4)
    first.metric("접수", f'{m["count"]}건')
    second.metric("최초 처리 완료", f'{m["decided"]} / {m["count"]}건')
    third.metric("초안 수정 문의", f'{m["edited"]}건')
    fourth.metric("최초 처리 중앙값", "—" if m["minutes"] is None else f'{m["minutes"]:,.1f}분')
    st.caption("최초 처리는 접수 이후의 첫 승인·보완 요청·이관입니다. 같은 문의의 반복 처리는 한 건으로 집계합니다.")
    if m["count"]:
        colors = {"일반 회신 검토": "#0ca892", "전문 검토": "#6485ef", "자료 보완": "#ffb34c",
                  "승인": "#0ca892", "보완 요청": "#ffb34c", "이관": "#6485ef", "발송(모의)": "#815fcd"}
        for col, name, kind in zip(st.columns(2, gap="medium"), ("담당자 배정", "현재 처리 상태"), ("routes", "states")):
            col.markdown("#### " + name)
            rows = []
            for label, count in m[kind].most_common():
                pct = 100 * count / m["count"]
                rows.append(f'<div class="bar-label"><span>{escape(label)}</span><b>{count}건</b><span>{pct:.0f}%</span></div>'
                            f'<div class="bar-bg"><i style="width:{pct:.2f}%;background:{colors.get(label, "#6c8da3")}"></i></div>')
            col.html('<div class="bar-stack">' + "".join(rows) + "</div>")
    else:
        st.info("선택한 기간에 접수된 문의가 없습니다.")


def show_evaluation():
    data = json.loads((APP / "data/operations/evaluation.json").read_text())
    results = data["results"]
    n = results["저장 모델"]["evaluated"]
    model = results["저장 모델"]["metrics"]
    rule = results["규칙"]["metrics"]
    st.caption(f'{data["date"]} 저장 평가 · 동일 문의 {n}건 · {data["model"]}')
    cols = st.columns(3)
    for col, label, key in zip(cols, ("분류 큐 일치", "모델 초안 통과", "전문 이관 누락"),
                               ("queue_correct", "validation_pass", "specialist_missed")):
        num, den = model[key]
        col.metric(label, f"{num} / {den}")
    rows = []
    for label, key in (("처리 큐 일치", "queue_correct"), ("요청 필드 일치", "field_set_correct"),
                       ("근거 인용 충족", "required_citations_present"), ("일반 초안 검사 통과", "validation_pass"),
                       ("전문 이관 누락", "specialist_missed")):
        rows.append({"평가 항목": label, **{name: f"{m[key][0]} / {m[key][1]}" for name, m in (("규칙", rule), ("저장 모델", model))}})
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption(f"전문 이관 평가 문의 {model['specialist_missed'][1]}건은 동일한 근거 그룹 {model['specialist_source_groups']}개를 사용했습니다.")
    with st.expander("평가 출처"):
        for title, item in results.items():
            st.text(f"{title} · {item['file']}\nSHA-256 · {item['sha256']}")
