"""여러 규칙이 함께 쓰는 '서류 읽기' 도우미: 말소 안 된 등기 고르기, 선순위 채권 합계, 주택 유형."""
from __future__ import annotations

from datetime import date

from app.core.rules.models import Registry, RegistryEntry

# 을구에서 내 보증금보다 앞설 수 있는 권리. (등기목적에 들어 있는 말, 화면에 보일 이름) — 앞에서부터 먼저 맞는 것으로 본다
SENIOR_KINDS = [("근저당", "근저당권"), ("저당", "저당권"), ("전세권", "전세권"), ("임차권", "임차권등기")]
# 설정 등기가 아니라 이미 있는 권리를 고친 등기. 금액을 두 번 세지 않도록 합계에서 뺀다
NOT_A_NEW_RIGHT = ("변경", "이전", "말소", "경정", "질권")
# 갑구의 권리 제한. '가압류'를 '압류'보다 먼저 본다
RESTRICTION_KINDS = [("가압류", "가압류"), ("압류", "압류"), ("가처분", "가처분"), ("경매", "경매개시결정"),
                     ("신탁", "신탁"), ("가등기", "가등기")]


def live(registry: Registry, section: str) -> list[RegistryEntry]:
    """말소되지 않은 등기."""
    return [e for e in registry.entries if e.section == section and not e.cancelled]


def _label(kind: str, table: list[tuple[str, str]]) -> str | None:
    squashed = kind.replace(" ", "")
    return next((label for word, label in table if word in squashed), None)


def senior_claims(registry: Registry) -> list[tuple[str, RegistryEntry]]:
    """을구의 말소 안 된 근저당권·저당권·전세권·임차권등기. (이름, 등기) 목록."""
    found = []
    for entry in live(registry, "을구"):
        label = _label(entry.kind, SENIOR_KINDS)
        if label and not any(word in entry.kind for word in NOT_A_NEW_RIGHT):
            found.append((label, entry))
    return found


def senior_total(registry: Registry) -> tuple[int, list[tuple[str, RegistryEntry]], bool]:
    """(금액 합계, 권리 목록, 금액을 모르는 권리가 있는지)."""
    claims = senior_claims(registry)
    return sum(e.amount or 0 for _, e in claims), claims, any(e.amount is None for _, e in claims)


def restrictions(registry: Registry) -> list[tuple[str, RegistryEntry]]:
    """갑구의 말소 안 된 압류·가압류·가처분·경매·신탁·가등기."""
    found = []
    for entry in live(registry, "갑구"):
        label = _label(entry.kind, RESTRICTION_KINDS)
        if label and "말소" not in entry.kind:
            found.append((label, entry))
    return found


def earliest_security_date(registry: Registry) -> tuple[date | None, bool]:
    """(가장 앞선 담보물권 접수일, 접수일을 모르는 담보물권이 있는지). 임차권등기는 담보물권이 아니라 뺀다."""
    securities = [e for label, e in senior_claims(registry) if label != "임차권등기"]
    dates = [e.received for e in securities if e.received]
    return (min(dates) if dates else None), any(e.received is None for e in securities)


def housing_type(main_use: str | None) -> str | None:
    """건축물대장 주용도 → rule_links.yaml의 housing_types 키. 주용도를 모르면 None."""
    if not main_use:
        return None
    use = main_use.replace(" ", "")
    if "다중생활" in use or "근린생활" in use or "숙박" in use:
        return "non_residential"
    if "오피스텔" in use:
        return "officetel"
    if "아파트" in use:
        return "apartment"
    if "연립" in use or "다세대" in use:
        return "row_multiplex"
    if "단독" in use or "다가구" in use or "다중주택" in use:
        return "detached_multi"
    if "공동주택" in use or "도시형생활주택" in use or "기숙사" in use:
        return "residential_other"       # 주택이지만 세부 유형을 모름
    return "non_residential"


def entry_line(label: str, entry: RegistryEntry) -> str:
    from app.core.rules.result import won
    parts = [label]
    if entry.received:
        parts.append(f"접수 {entry.received.isoformat()}")
    if entry.amount is not None:
        parts.append(won(entry.amount))
    if entry.holder:
        parts.append(entry.holder)
    return " · ".join(parts)
