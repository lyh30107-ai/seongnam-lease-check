"""R7 최우선변제 대상 여부. 보증금이 성남시 소액임차인 기준 안에 드는지, 보호 금액은 얼마인지.

기준은 '지금'이 아니라 등기부에서 가장 앞선 담보물권을 취득한 날의 시행령으로 정해진다(small_deposit.py).
주택 임대차의 소액임차인 여부는 보증금만으로 본다(월세는 환산하지 않는다).
"""
from __future__ import annotations

from app.core.rules.models import CheckInput
from app.core.rules.reading import earliest_security_date
from app.core.rules.result import Finding, Status, won
from app.core.rules.small_deposit import seongnam_standard


def check(inp: CheckInput) -> Finding:
    missing = []
    if not inp.contract or inp.contract.deposit is None:
        missing.append("계약서의 보증금")
    if not inp.registry:
        missing.append("등기부(을구)")
    if missing:
        return Finding("R7", Status.UNKNOWN, "최우선변제 대상인지 확인하지 못했습니다.", missing=missing)

    deposit = inp.contract.deposit
    first, date_unknown = earliest_security_date(inp.registry)
    if date_unknown:
        return Finding("R7", Status.UNKNOWN, "접수일을 읽지 못한 담보물권이 있어 적용할 기준을 정하지 못했습니다.",
                       missing=["을구 담보물권의 접수일"])
    standard = seongnam_standard(first)
    if standard is None:
        return Finding("R7", Status.UNKNOWN, f"가장 앞선 담보물권 접수일({first})이 소액임차인 제도 시행 전이라 기준을 정하지 못했습니다.")

    basis = (f"가장 앞선 담보물권 접수일 {first.isoformat()} 당시의 기준({standard.decree})" if first
             else f"말소 안 된 담보물권이 없어 현행 기준({standard.decree})")
    values = {"deposit": deposit, "tenant_max": standard.tenant_max, "priority": standard.priority,
              "basis_date": first.isoformat() if first else None, "decree": standard.decree,
              "house_value_cap": standard.house_value_cap}
    details = [f"적용 기준: {basis}. 성남시는 '{standard.region}' 구분에 듭니다."]
    if first is None:
        details.append("나중에 근저당권 등이 새로 설정되면 그 설정일의 기준이 적용됩니다.")
    if standard.transition_unclear:
        return Finding("R7", Status.UNKNOWN, "이 시기(1987.12.1.~1990.2.18.)에 설정된 담보물권은 어느 기준을 적용할지 법령만으로 분명하지 않습니다.",
                       details, values)
    if deposit <= standard.tenant_max:
        values["protected"] = min(deposit, standard.priority)
        details += ["최우선변제 금액의 합계는 주택가액의 2분의 1을 넘지 못합니다.",
                    "경매신청 등기 전에 입주와 전입신고(대항요건)를 갖춰야 합니다."]
        return Finding("R7", Status.NOTE,
                       f"보증금 {won(deposit)}은 성남시 소액임차인 기준({won(standard.tenant_max)} 이하) 안에 듭니다. "
                       f"다른 담보물권보다 먼저 받을 수 있는 금액은 최대 {won(values['protected'])}입니다.", details, values)
    details.append("최우선변제 대상이 아니면 전입신고와 확정일자를 갖춘 순서에 따라 배당받습니다.")
    return Finding("R7", Status.NOTE,
                   f"보증금 {won(deposit)}은 성남시 소액임차인 기준({won(standard.tenant_max)} 이하)을 넘어 최우선변제 대상이 아닙니다.",
                   details, values)
