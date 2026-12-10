"""R8 보증보험 가입 가능성(참고용). 공시가격 × 적용비율과 보증금을 비교한다.

숫자는 app/data/reference/hug_guarantee.yaml(HUG 전세보증금반환보증 안내 문서 기준)에 있다.
실제 심사는 HUG가 하고, 주택 유형에 따라 KB시세 등 다른 가격을 먼저 쓴다. 그래서 기준 안에 들어도 '이상 없음'이 아니라 '참고'다.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from app.core.rules.models import CheckInput
from app.core.rules.reading import housing_type, restrictions, senior_total
from app.core.rules.result import Finding, Status, won

TABLE = Path(__file__).resolve().parents[2] / "data" / "reference" / "hug_guarantee.yaml"


@lru_cache(maxsize=1)
def params() -> dict:
    return yaml.safe_load(TABLE.read_text(encoding="utf-8"))


def check(inp: CheckInput) -> Finding:
    p = params()
    missing = []
    if not inp.official_price:
        missing.append("공시가격")
    if not inp.contract or inp.contract.deposit is None:
        missing.append("계약서의 보증금")
    if missing:
        return Finding("R8", Status.UNKNOWN, "보증보험 가입 가능성을 계산하지 못했습니다.", missing=missing)

    contract, deposit = inp.contract, inp.contract.deposit
    house_price = round(inp.official_price * p["official_price_multiplier"])
    limit = round(house_price * p["guarantee_ratio"])
    senior, _, senior_unknown = senior_total(inp.registry) if inp.registry else (0, [], True)
    values = {"official_price": inp.official_price, "house_price": house_price, "limit": limit,
              "deposit": deposit, "senior_total": None if senior_unknown else senior}
    kind = housing_type(inp.ledger.main_use) if inp.ledger else None
    problems, unchecked = [], []

    if senior_unknown:
        unchecked.append("선순위 채권 금액을 몰라 보증금만으로 비교했습니다.")
        senior = 0
    if deposit + senior > limit:
        problems.append(f"보증금과 선순위 채권을 더한 {won(deposit + senior)}이 주택가격의 {p['guarantee_ratio']:.0%}인 한도 {won(limit)}보다 많습니다.")
    if senior > house_price * p["senior_ratio_max"]:
        problems.append(f"선순위 채권 {won(senior)}이 주택가격의 {p['senior_ratio_max']:.0%}인 {won(round(house_price * p['senior_ratio_max']))}보다 많습니다.")
    rent = contract.monthly_rent or 0
    converted = deposit + round(rent * 12 / p["conversion_rate"])
    if converted > p["deposit_cap_capital_area"]:
        problems.append(f"보증금(월세 환산 포함) {won(converted)}이 수도권 한도 {won(p['deposit_cap_capital_area'])}보다 많습니다.")
    if inp.registry and restrictions(inp.registry):
        problems.append("갑구에 압류·가압류·가처분·경매·가등기 같은 권리침해사항이 있으면 가입할 수 없습니다(R4 참고).")
    if kind == "non_residential":
        problems.append("근린생활시설 등 주택이 아닌 건물은 보증 대상이 아닙니다(R5 참고).")
    if inp.ledger and inp.ledger.violation and kind != "apartment":
        problems.append("건축물대장에 위반건축물로 적혀 있으면 가입할 수 없습니다(아파트 제외).")
    if contract.direct_deal:
        problems.append("공인중개사를 통해 체결한 계약서여야 합니다(직거래 계약).")
    if contract.start_date and contract.end_date:
        months = (contract.end_date.year - contract.start_date.year) * 12 + contract.end_date.month - contract.start_date.month
        if months < p["min_lease_months"]:
            problems.append("계약기간이 1년 이상이어야 합니다.")
    else:
        unchecked.append("계약기간을 몰라 '1년 이상' 조건은 보지 못했습니다.")

    notes = [f"주택가격은 공시가격 {won(inp.official_price)}의 {p['official_price_multiplier']:.0%}에 해당하는 {won(house_price)}으로 계산했습니다."]
    if kind in ("apartment", "officetel"):
        notes.append("아파트·오피스텔은 HUG가 KB시세 등 시세 정보를 먼저 쓰므로 실제 주택가격은 이 계산과 다를 수 있습니다.")
    if kind == "detached_multi":
        notes.append("단독·다중·다가구주택은 다른 세입자들의 선순위 보증금까지 더해 주택가격의 80% 이내여야 하는데, 그 금액은 여기서 알 수 없습니다.")
    notes.append("가입 여부는 HUG 심사로 정해집니다. 이 결과는 참고용입니다.")

    if problems:
        return Finding("R8", Status.CHECK, "공시가격 기준으로 보면 전세보증금반환보증 가입 조건에 맞지 않는 항목이 있습니다.",
                       problems + unchecked + notes, values)
    return Finding("R8", Status.NOTE,
                   f"공시가격 기준으로는 보증금 {won(deposit)}이 보증 한도 {won(limit - senior)} 안에 듭니다.",
                   unchecked + notes, values)
