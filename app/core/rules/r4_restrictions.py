"""R4 갑구 권리 제한. 말소 안 된 압류·가압류·가처분·경매·신탁(·가등기)이 있는지.

PRD 목록에 가등기를 더했다. 소유권이전청구권 가등기도 갑구의 권리 제한이고, HUG 가입 조건 문서도 권리침해사항으로 든다.
"""
from __future__ import annotations

from app.core.rules.models import CheckInput
from app.core.rules.reading import entry_line, restrictions
from app.core.rules.result import Finding, Status

ADVICE = {
    "신탁": "신탁된 집은 수탁자(신탁회사 등)의 동의 없이 맺은 임대차로는 보호받기 어렵습니다. 신탁원부를 발급받아 임대 권한이 누구에게 있는지 확인하세요.",
    "경매개시결정": "경매가 진행 중인 집입니다.",
    "가처분": "가처분 뒤에 한 등기는 나중에 말소될 수 있습니다.",
    "가등기": "가등기에 따라 본등기가 되면 그 뒤의 권리는 밀릴 수 있습니다.",
}


def check(inp: CheckInput) -> Finding:
    if not inp.registry:
        return Finding("R4", Status.UNKNOWN, "등기부가 없어 갑구를 확인하지 못했습니다.", missing=["등기부(갑구)"])
    found = restrictions(inp.registry)
    if not found:
        return Finding("R4", Status.OK, "갑구에 말소 안 된 압류·가압류·가처분·경매·신탁·가등기가 없습니다.",
                       ["등기부를 뗀 뒤에 새로 생겼을 수 있으니 계약 당일과 잔금일에 다시 확인하세요."])
    labels = list(dict.fromkeys(label for label, _ in found))
    details = [entry_line(label, e) for label, e in found] + [ADVICE[label] for label in labels if label in ADVICE]
    return Finding("R4", Status.CHECK, f"갑구에 말소 안 된 {', '.join(labels)} 등기가 있습니다.", details,
                   {"kinds": labels, "count": len(found)})
