"""R1 임대인 = 등기부 소유자. 계약서 임대인과 등기부 소유자 이름이 같은지(공동소유면 전원)."""
from __future__ import annotations

from app.core.rules.models import CheckInput
from app.core.rules.reading import restrictions
from app.core.rules.result import Finding, Status


def _norm(name: str) -> str:
    return "".join(name.split())


def check(inp: CheckInput) -> Finding:
    contract, registry = inp.contract, inp.registry
    missing = []
    if not contract or not contract.landlords:
        missing.append("계약서의 임대인 이름")
    if not registry or not registry.owners:
        missing.append("등기부의 소유자 이름")
    if missing:
        return Finding("R1", Status.UNKNOWN, "임대인과 등기부 소유자를 비교하지 못했습니다.", missing=missing)

    landlords = {_norm(n): n for n in contract.landlords}
    owners = {_norm(o.name): o.name for o in registry.owners}
    not_owner = [landlords[k] for k in landlords if k not in owners]
    absent = [owners[k] for k in owners if k not in landlords]
    values = {"landlords": list(landlords.values()), "owners": list(owners.values())}
    details = ["이름만 비교했습니다. 같은 이름의 다른 사람일 수 있으니 신분증으로 본인인지 확인하세요."]
    if any(label == "신탁" for label, _ in restrictions(registry)):
        details.append("신탁 등기가 있습니다. 등기부의 소유자는 수탁자(신탁회사 등)이므로 R4 결과를 함께 보세요.")
    if contract.signed_by_agent:
        details.append("대리인과 계약하는 경우입니다. 위임장과 인감증명서를 확인하세요.")

    if not_owner:
        return Finding("R1", Status.CHECK,
                       f"계약서의 임대인({', '.join(not_owner)})이 등기부의 소유자({', '.join(owners.values())})와 다릅니다.",
                       details, values)
    if absent:
        return Finding("R1", Status.CHECK,
                       f"등기부에는 소유자가 {len(owners)}명인데 계약서 임대인에 {', '.join(absent)}이(가) 없습니다.",
                       ["공동소유 주택은 소유자 모두가 임대인으로 계약하는지 확인하세요.", *details], values)
    status = Status.NOTE if contract.signed_by_agent else Status.OK
    return Finding("R1", status, "계약서의 임대인과 등기부의 소유자 이름이 같습니다.", details, values)
