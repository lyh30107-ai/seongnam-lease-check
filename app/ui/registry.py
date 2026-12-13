import base64

import streamlit as st

from app.core.lookups import LookupError
from app.core.registry_sample import read_registry_document, SAMPLE_REGISTRY


def registry_evidence(doc, key):
    st.subheader("등기부 원문 근거", anchor=False)
    st.caption(f"{doc['source']} · 파일 버전 {doc['doc_version_hash'][:12]}")
    for message in doc["warnings"]:
        st.warning(message)
    facts = doc["registry_facts"]
    selected = st.selectbox("원문에서 확인할 항목", range(len(facts)), format_func=lambda i: facts[i]["label"],
                            key=f"registry-row-{key}-{doc['doc_version_hash']}")
    by_id = {e["evidence_id"]: e for e in doc["evidence"]}
    for ref in facts[selected]["evidence_ids"]:
        item = by_id[ref]
        location = item.get("location") or f"OCR {item['line']}행"
        st.caption(f"PDF {item['page']}쪽 · {location}")
        if item.get("image_png"):
            st.image(base64.b64decode(item["image_png"]), width="content")
        else:
            st.caption("원문 위치 (0~1) " + ", ".join(f"{v:.3f}" for v in item["bbox"]))
        st.text("원판독 · " + item["raw_text"])


def registry_upload(data, filename, attach_button):
    doc = st.session_state.get("lookup_attachment")
    if not doc or doc.get("kind") != "registry":
        if not st.button("등기부 동·호와 권리 행 읽기", type="primary"):
            st.caption("각 쪽의 소재지와 동·호를 대조한 뒤 갑구·을구의 권리 행을 확인합니다.")
            return
        try:
            with st.spinner("등기부의 글자와 원문 행을 대조하는 중…"):
                doc = read_registry_document(data, filename)
        except LookupError as exc:
            st.error(str(exc))
            return
        st.session_state.lookup_attachment = doc
    st.markdown(f"#### {doc['unit']}")
    for fact in doc["registry_facts"]:
        if fact["label"] != doc["unit"]:
            st.write(fact["label"])
    attach_button(doc)
    registry_evidence(doc, "upload")


def sample_registry(key):
    data = SAMPLE_REGISTRY.read_bytes()
    doc = read_registry_document(data, SAMPLE_REGISTRY.name)
    st.download_button("가상 등기부 PDF 내려받기", data, file_name=SAMPLE_REGISTRY.name,
                       mime="application/pdf", key=f"sample-pdf-{key}", on_click="ignore")
    registry_evidence(doc, key)
    return doc
