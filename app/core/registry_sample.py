"""Load the synthetic registry only when its PDF matches the saved evidence."""
import base64
import hashlib

from app.core.agent.attachments import _filename
from app.core.agent.saved_cases import CASES_DIR, load_case, image_path
from app.core.lookups import LookupError
from app.core.registry_scan import read_registry_pdf

SAMPLE_REGISTRY = CASES_DIR / "CASE-03-synthetic-registry.pdf"
SAMPLE_HASH = "ec7d2f39a6a6b290e90c27c2c9cd7351da4246e75a09edcd9857b349aad98a50"


def _sample_attachment(name, digest):
    case = load_case("CASE-03")
    evidence, facts = [], []
    for row in case["evidence"]:
        if row["doc_version_hash"] != digest:
            raise LookupError("가상 등기부와 저장 근거의 문서 버전이 다릅니다.")
        evidence.append({**row, "value": row["normalized_value"], "line": row["rank"],
                         "location": f"{row['section']} {row['rank']}번",
                         "image_png": base64.b64encode(image_path(row).read_bytes()).decode()})
    by_field = {r["field"]: r for r in evidence}
    cancellation = by_field["cancellation_target"]
    facts.append({"label": cancellation["claim"], "evidence_ids": [
        cancellation["evidence_id"], by_field["cancelled_target_row"]["evidence_id"]]})
    active = by_field["remaining_max_claim"]
    facts.append({"label": active["claim"], "evidence_ids": [active["evidence_id"]]})
    return {"kind": "registry", "filename": name, "unit": "103동 801호", "doc_version_hash": digest,
            "source": "가상 CASE-03 · 저장 판독", "saved_response": True, "registry_facts": facts,
            "evidence": evidence, "warnings": []}


def read_registry_document(data, filename):
    name = _filename(data, filename)
    digest = hashlib.sha256(data).hexdigest()
    if digest == SAMPLE_HASH:
        return _sample_attachment(name, digest)
    return read_registry_pdf(data, name)
