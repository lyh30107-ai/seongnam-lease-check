"""R10 필수 항목·특약 누락. 잔금일·관리비 미기재, 근저당 말소나 전입·확정일자 관련 특약이 빠졌는지.

특약은 문장에 들어 있는 낱말로 찾는다. 다른 표현으로 적혀 있으면 놓칠 수 있어서, 못 찾은 경우의 문구는
"빠졌다"가 아니라 "찾지 못했다"로 쓴다.
"""
from __future__ import annotations

import re

from app.core.rules.models import CheckInput
from app.core.rules.reading import senior_claims
from app.core.rules.result import Finding, Status

MORTGAGE = re.compile(r"근저당|저당권|담보권|융자|대출")
REMOVAL = re.compile(r"말소|상환|변제|감액|해지")
NO_NEW = re.compile(r"설정.{0,12}(않|없|아니|금지|못)|(않|없|금지).{0,12}설정")


def _squash(term: str) -> str:
    return "".join(term.split())


def has_mortgage_removal_term(terms: list[str]) -> bool:
    """예: '임대인은 잔금일까지 근저당권을 말소한다'"""
    return any(MORTGAGE.search(t) and REMOVAL.search(t) for t in map(_squash, terms))


def has_no_new_security_term(terms: list[str]) -> bool:
    """예: 표준계약서 특약 '…확정일자를 받기로 하고, 임대인은 … 다음날까지 저당권 등 담보권을 설정할 수 없다'"""
    return any(MORTGAGE.search(t) and NO_NEW.search(t) for t in map(_squash, terms))


def check(inp: CheckInput) -> Finding:
    contract = inp.contract
    if not contract:
        return Finding("R10", Status.UNKNOWN, "계약서가 없어 필수 항목과 특약을 확인하지 못했습니다.", missing=["계약서"])
    if not contract.terms_section_reviewed:
        return Finding("R10", Status.UNKNOWN, "잔금일·관리비·특약란을 판독하지 않아 기재 여부를 확인할 수 없습니다.",
                       missing=["계약서 잔금일·관리비·특약란"])

    absent, unchecked = [], []
    if contract.balance_date is None:
        absent.append("잔금 지급일이 적혀 있지 않습니다.")
    if contract.maintenance_fee is None and not contract.maintenance_fee_noted:
        absent.append("관리비가 적혀 있지 않습니다(없으면 '없음', 정액이 아니면 항목과 산정방식을 적습니다).")

    terms = contract.special_terms
    mortgages = [e for label, e in senior_claims(inp.registry) if label in ("근저당권", "저당권")] if inp.registry else None
    if terms is None:
        unchecked.append("특약란을 읽지 못해 특약은 확인하지 못했습니다.")
    else:
        if not has_no_new_security_term(terms):
            absent.append("전입신고·확정일자를 받을 때까지 임대인이 담보권을 설정하지 않는다는 특약을 찾지 못했습니다.")
        if mortgages is None:
            unchecked.append("등기부가 없어 근저당 말소 특약이 필요한지는 보지 못했습니다.")
        elif mortgages and not has_mortgage_removal_term(terms):
            absent.append(f"말소 안 된 근저당권이 {len(mortgages)}건 있는데, 이를 말소(또는 감액)한다는 특약을 찾지 못했습니다.")
    values = {"balance_date": contract.balance_date.isoformat() if contract.balance_date else None,
              "maintenance_fee": contract.maintenance_fee, "special_terms": len(terms) if terms is not None else None}
    note = ["특약은 문장 속 낱말로 찾았습니다. 다른 표현으로 적혀 있을 수 있으니 계약서를 직접 확인하세요."] if terms is not None else []
    missing = ["계약서 특약란"] if terms is None else []

    if absent:
        return Finding("R10", Status.CHECK, f"계약서에서 확인할 항목이 {len(absent)}개 있습니다.", absent + unchecked + note, values, missing)
    if unchecked:
        return Finding("R10", Status.UNKNOWN, "잔금일과 관리비는 적혀 있지만 특약은 다 확인하지 못했습니다.", unchecked + note, values, missing)
    return Finding("R10", Status.OK, "잔금일과 관리비가 적혀 있고, 확인 대상 특약을 찾았습니다.", note, values)
