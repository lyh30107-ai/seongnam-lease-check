"""R9 매물 광고 vs 계약서. 보증금·월세·관리비가 광고와 다른지."""
from __future__ import annotations

from app.core.rules.models import CheckInput
from app.core.rules.result import Finding, Status, won

ITEMS = [("deposit", "보증금"), ("monthly_rent", "월세"), ("maintenance_fee", "관리비")]


def check(inp: CheckInput) -> Finding:
    missing = []
    if not inp.listing:
        missing.append("매물 광고 내용")
    if not inp.contract:
        missing.append("계약서")
    if missing:
        return Finding("R9", Status.UNKNOWN, "매물 광고와 계약서를 비교하지 못했습니다.", missing=missing)

    different, same, skipped, values = [], [], [], {}
    for key, label in ITEMS:
        advertised, written = getattr(inp.listing, key), getattr(inp.contract, key)
        values[key] = {"listing": advertised, "contract": written}
        if advertised is None or written is None:
            skipped.append(f"{label}: {'광고' if advertised is None else '계약서'}에 금액이 없어 비교하지 못했습니다.")
        elif advertised != written:
            different.append(f"{label}: 광고 {won(advertised)} / 계약서 {won(written)}")
        else:
            same.append(label)
    if different:
        return Finding("R9", Status.CHECK, f"광고와 계약서에서 금액이 다른 항목이 있습니다: {', '.join(d.split(':')[0] for d in different)}.",
                       different + skipped, values)
    if not same:
        return Finding("R9", Status.UNKNOWN, "광고와 계약서에서 비교할 금액을 찾지 못했습니다.", skipped, values)
    status = Status.NOTE if skipped else Status.OK
    return Finding("R9", status, f"광고와 계약서의 금액이 같습니다({'·'.join(same)}).", skipped, values)
