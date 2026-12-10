"""R3 선순위 채권 비율. (말소 안 된 선순위 채권 합계 + 보증금) ÷ 추정 시세. 70% 이상 참고, 80% 이상 확인 필요.

PRD는 '채권최고액 합계'라고 적었다. 여기서는 근저당권 채권최고액에 더해, 말소 안 된 전세권의 전세금과
임차권등기의 보증금도 합계에 넣는다(둘 다 내 보증금보다 먼저 받아 갈 수 있는 돈이라서). 빼려면 reading.SENIOR_KINDS를 고친다.
"""
from __future__ import annotations

from app.core.rules.models import CheckInput
from app.core.rules.reading import entry_line, housing_type, senior_total
from app.core.rules.result import Finding, Status, won

NOTE_RATIO = 0.70
CHECK_RATIO = 0.80


def check(inp: CheckInput) -> Finding:
    missing = []
    if not inp.registry:
        missing.append("등기부(을구)")
    if not inp.contract or inp.contract.deposit is None:
        missing.append("계약서의 보증금")
    if missing:
        return Finding("R3", Status.UNKNOWN, "선순위 채권 비율을 계산하지 못했습니다.", missing=missing)

    deposit = inp.contract.deposit
    total, claims, amount_unknown = senior_total(inp.registry)
    details = [entry_line(label, e) for label, e in claims] or ["을구에 말소 안 된 근저당권·전세권·임차권등기가 없습니다."]
    if any(label == "임차권등기" for label, _ in claims):
        details.append("임차권등기가 있습니다. 이전 세입자가 보증금을 돌려받지 못해 한 등기일 수 있습니다.")
    if inp.ledger and housing_type(inp.ledger.main_use) == "detached_multi":
        details.append("단독·다가구주택은 먼저 들어온 다른 세입자들의 보증금도 앞설 수 있는데, 등기부에는 나오지 않아 이 합계에 없습니다.")
    values = {"senior_total": total, "deposit": deposit, "market_price": inp.market_price,
              "note_ratio": NOTE_RATIO, "check_ratio": CHECK_RATIO}

    if amount_unknown:
        return Finding("R3", Status.UNKNOWN, "금액을 읽지 못한 선순위 권리가 있어 비율을 계산하지 못했습니다.",
                       details, values, ["을구 권리의 금액(채권최고액 등)"])
    if not inp.market_price:
        return Finding("R3", Status.UNKNOWN,
                       f"선순위 채권 합계는 {won(total)}, 보증금은 {won(deposit)}입니다. 추정 시세가 없어 비율은 계산하지 못했습니다.",
                       details, values, ["추정 시세(실거래가)"])

    ratio = (total + deposit) / inp.market_price
    values["ratio"] = round(ratio, 4)
    if inp.market_price_basis:
        details.append(f"추정 시세 {won(inp.market_price)}의 근거: {inp.market_price_basis}")
    details.append("추정 시세는 실제 매매가나 경매 낙찰가와 다를 수 있습니다.")
    summary = (f"선순위 채권 {won(total)}과 보증금 {won(deposit)}을 더하면 추정 시세 {won(inp.market_price)}의 "
               f"{ratio:.0%}입니다")
    if ratio >= CHECK_RATIO:
        return Finding("R3", Status.CHECK, f"{summary}(기준 {CHECK_RATIO:.0%} 이상).", details, values)
    if ratio >= NOTE_RATIO:
        return Finding("R3", Status.NOTE, f"{summary}(기준 {NOTE_RATIO:.0%} 이상).", details, values)
    return Finding("R3", Status.OK, f"{summary}(기준 {NOTE_RATIO:.0%} 미만).", details, values)
