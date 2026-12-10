"""R6 중개사무소 등록. 계약서의 등록번호·상호가 조회되고 일치하는지."""
from __future__ import annotations

import re

from app.core.rules.models import CheckInput
from app.core.rules.result import Finding, Status

OPEN = ("영업", "정상")     # 조회 결과의 상태가 이 말을 담고 있으면 영업 중으로 본다


def _core(name: str) -> str:
    """'행복 공인중개사사무소'와 '행복공인중개사'를 같은 상호로 본다."""
    return re.sub(r"(공인중개사사무소|공인중개사|부동산중개법인|부동산중개|부동산|중개사무소|사무소)$", "", "".join(name.split()))


def check(inp: CheckInput) -> Finding:
    contract = inp.contract
    if contract and contract.direct_deal:
        return Finding("R6", Status.NOTE, "중개사 없이 직거래하는 계약이라 중개사무소를 점검하지 않았습니다.",
                       ["직거래는 중개사고에 대한 손해배상책임 보장(보증보험·공제)이 없습니다."])
    broker = contract.broker if contract else None
    if not broker or not broker.registration_no:
        return Finding("R6", Status.UNKNOWN, "계약서에서 중개사무소 등록번호를 찾지 못했습니다.", missing=["계약서의 중개사무소 등록번호"])
    values = {"registration_no": broker.registration_no, "office_name": broker.office_name}
    lookup = inp.broker_lookup
    if lookup is None:
        return Finding("R6", Status.UNKNOWN, "중개사무소 등록 정보를 조회하지 못했습니다.", values=values, missing=["중개사무소 조회 결과"])
    if not lookup.found:
        return Finding("R6", Status.CHECK, f"등록번호 {broker.registration_no}로 조회되는 중개사무소가 없습니다.",
                       ["등록번호를 잘못 읽었을 수도 있습니다. 사무소에 걸린 등록증 원본과 대조하세요."], values)

    values.update(found_name=lookup.office_name, status=lookup.status)
    problems = []
    if broker.office_name and lookup.office_name and _core(broker.office_name) != _core(lookup.office_name):
        problems.append(f"상호가 다릅니다: 계약서 '{broker.office_name}' / 조회 결과 '{lookup.office_name}'")
    if broker.representative and lookup.representative and "".join(broker.representative.split()) != "".join(lookup.representative.split()):
        problems.append(f"대표자가 다릅니다: 계약서 '{broker.representative}' / 조회 결과 '{lookup.representative}'")
    if lookup.status and not any(word in lookup.status for word in OPEN):
        problems.append(f"조회된 상태가 '{lookup.status}'입니다.")
    if problems:
        return Finding("R6", Status.CHECK, "중개사무소 조회 결과가 계약서와 다르거나 영업 중이 아닙니다.", problems, values)
    details = [] if lookup.status else ["영업 상태는 조회 결과에 없어 확인하지 못했습니다."]
    return Finding("R6", Status.OK, "계약서의 중개사무소가 등록번호로 조회되고 상호가 같습니다.", details, values)
