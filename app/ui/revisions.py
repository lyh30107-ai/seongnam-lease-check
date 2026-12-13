from difflib import SequenceMatcher
from html import escape

import streamlit as st

from app.core.agent.models import KST


def revision_values(step):
    if step.before is not None and step.after is not None:
        return step.before, step.after
    if step.action == "기명 정정":
        location, separator, names = step.note.partition(" · ")
        if separator and " → " in names:
            return tuple(names.split(" → ", 1))
    if step.action in ("편집", "초안 복원") and step.note.startswith("수정 전\n"):
        before, separator, after = step.note.removeprefix("수정 전\n").partition("\n수정 후\n")
        if separator:
            return before, after.rsplit("\n검사 결과 · ", 1)[0]
    return None


def highlighted(before, after):
    left, right = [], []
    for tag, i, j, k, l in SequenceMatcher(None, before, after).get_opcodes():
        old, new = escape(before[i:j]), escape(after[k:l])
        left.append(f"<del>{old}</del>" if old and tag != "equal" else old)
        right.append(f"<ins>{new}</ins>" if new and tag != "equal" else new)
    return "".join(left), "".join(right)


@st.dialog("수정 전후 비교", width="large")
def show_revision_dialog(ticket):
    changes = [(i, s) for i, s in enumerate(ticket.steps) if revision_values(s) is not None]
    def label(item):
        i, s = item
        scope = " · " + s.note.partition(" · ")[0] if s.action == "기명 정정" else ""
        return f"{s.at.astimezone(KST):%m.%d %H:%M:%S} · {s.action}{scope} · {s.actor} (기록 {i+1})"
    _, selected = st.selectbox("변경 기록", list(reversed(changes)), format_func=label,
                               key=f"revision_{ticket.id}_{len(ticket.steps)}")
    st.caption(f"{ticket.case_id or ticket.id}　{selected.at.astimezone(KST):%Y.%m.%d %H:%M:%S} KST　{selected.actor}")
    before, after = revision_values(selected)
    left, right = highlighted(before, after)
    st.html(f'<div class="revision-pair"><section><b>수정 전</b><p>{left}</p></section>'
            f'<section><b>수정 후</b><p>{right}</p></section></div>')
    if "\n검사 결과 · " in selected.note:
        st.caption("저장 당시 검사 결과 · " + selected.note.rsplit("\n검사 결과 · ", 1)[1])


def revision_button(ticket):
    if any(revision_values(s) is not None for s in ticket.steps):
        if st.button("수정 전후 비교", key=f"revision_open_{ticket.id}", width="stretch"):
            show_revision_dialog(ticket)
