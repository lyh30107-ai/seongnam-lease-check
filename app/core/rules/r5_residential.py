"""R5 주거용 건물 여부. 건축물대장 주용도가 근린생활시설 같은 비주거용인지."""
from __future__ import annotations

from app.core.rules.models import CheckInput
from app.core.rules.reading import housing_type
from app.core.rules.result import Finding, Status


def check(inp: CheckInput) -> Finding:
    ledger = inp.ledger
    if not ledger or not ledger.main_use:
        return Finding("R5", Status.UNKNOWN, "건축물대장의 주용도를 확인하지 못했습니다.", missing=["건축물대장 주용도"])
    kind = housing_type(ledger.main_use)
    values = {"main_use": ledger.main_use, "housing_type": kind, "violation": ledger.violation}
    details = []
    if ledger.violation:
        details.append("건축물대장에 위반건축물로 표시되어 있습니다.")
    elif ledger.violation is None:
        details.append("위반건축물 표시 여부는 확인하지 못했습니다.")

    if kind == "non_residential":
        return Finding("R5", Status.CHECK, f"건축물대장의 주용도가 주택이 아닙니다({ledger.main_use}).",
                       ["주택이 아닌 용도의 건물은 전세보증금반환보증 대상에서 빠질 수 있습니다.", *details], values)
    if ledger.violation:
        return Finding("R5", Status.CHECK, f"주용도는 {ledger.main_use}이지만 위반건축물로 표시되어 있습니다.", details, values)
    if kind == "officetel":
        return Finding("R5", Status.NOTE, f"건축법상 업무시설인 오피스텔입니다({ledger.main_use}).",
                       ["실제로 주거용으로 쓰는지, 계약서나 중개대상물 확인·설명서에 '주거용'으로 적혀 있는지 확인하세요.", *details], values)
    return Finding("R5", Status.OK, f"건축물대장의 주용도가 주택입니다({ledger.main_use}).", details, values)
