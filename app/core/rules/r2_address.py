"""R2 주소 일치. 계약서·등기부·건축물대장의 주소와 동·호수가 같은지."""
from __future__ import annotations

import re
from itertools import combinations

from app.core.rules.models import Address, CheckInput
from app.core.rules.result import Finding, Status

SIDO = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
        "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원특별자치도": "강원",
        "강원도": "강원", "충청북도": "충북", "충청남도": "충남", "전북특별자치도": "전북", "전라북도": "전북",
        "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주"}


def _norm(text: str) -> str:
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", text)      # (야탑동, OO아파트) 같은 참고 표기는 뺀다
    for long, short in SIDO.items():
        text = text.replace(long, short)
    return re.sub(r"[\s,]", "", text)


def _same_base(a: Address, b: Address) -> bool | None:
    """도로명끼리 또는 지번끼리 비교한다. 같은 종류의 주소가 없으면 None(비교 불가)."""
    for x, y in ((a.road, b.road), (a.lot, b.lot)):
        if x and y:
            nx, ny = _norm(x), _norm(y)
            return nx == ny or nx.endswith(ny) or ny.endswith(nx)   # 한쪽에 시·도가 빠진 경우는 같은 것으로 본다
    return None


def _unit(text: str | None, suffix: str) -> str | None:
    """'제101동'→'101', '제3층 제302호'→'302', 'B01호'→'B1', '가동'→'가'"""
    if not text:
        return None
    squashed = re.sub(r"\s", "", text).upper()
    numbers = re.findall(r"([A-Z]*)(\d+)", squashed)
    if numbers:
        letters, digits = numbers[-1]
        return f"{letters}{int(digits)}"
    return re.sub(rf"^제|{suffix}$", "", squashed) or None


def check(inp: CheckInput) -> Finding:
    docs = {"계약서": inp.contract.address if inp.contract else None,
            "등기부": inp.registry.address if inp.registry else inp.registry_title_address,
            "건축물대장": inp.ledger.address if inp.ledger else None}
    missing = [name for name, addr in docs.items() if addr is None or not (addr.road or addr.lot)]
    present = {name: addr for name, addr in docs.items() if name not in missing}

    different, one_sided, not_comparable, compared = [], [], [], 0
    for (n1, a1), (n2, a2) in combinations(present.items(), 2):
        base = _same_base(a1, a2)
        if base is None:
            not_comparable.append(f"{n1}와 {n2}: 한쪽은 도로명, 한쪽은 지번이라 주소를 비교하지 못했습니다.")
        else:
            compared += 1
            if not base:
                different.append(f"{n1}와 {n2}의 주소가 다릅니다: {a1.road or a1.lot} / {a2.road or a2.lot}")
        for label, suffix, u1, u2 in (("동", "동", a1.dong, a2.dong), ("호수", "호", a1.ho, a2.ho)):
            v1, v2 = _unit(u1, suffix), _unit(u2, suffix)
            if v1 and v2:
                compared += 1
                if v1 != v2:
                    different.append(f"{n1}와 {n2}의 {label} 표기가 다릅니다: {u1} / {u2}")
            elif v1 or v2:
                one_sided.append(f"{label} 표기가 {n1 if v1 else n2}에만 있습니다({n1}와 {n2} 비교): {u1 or u2}")

    values = {name: vars(addr) for name, addr in present.items()}
    if different:
        return Finding("R2", Status.CHECK, "서류 사이에 주소나 동·호수가 다른 곳이 있습니다.",
                       different + one_sided + not_comparable, values, missing)
    if not compared:
        return Finding("R2", Status.UNKNOWN, "주소를 비교할 서류가 부족합니다.", not_comparable, values, missing)
    if one_sided:
        return Finding("R2", Status.NOTE, "주소는 같지만 동·호수가 한쪽 서류에만 적혀 있습니다.",
                       one_sided + ["단독·다가구주택은 등기부에 호수가 없을 수 있습니다. 다세대·아파트라면 동·호수까지 같아야 합니다."]
                       + not_comparable, values, missing)
    names = "·".join(present)
    return Finding("R2", Status.OK, f"{names}에서 대조한 주소 항목이 일치합니다.", not_comparable, values, missing)
