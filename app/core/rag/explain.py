"""점검 결과 설명(F5). 규칙 판정(Finding)에 근거 자료와 용어 풀이를 붙인다.

여기서는 검색도 LLM도 쓰지 않는다. 근거는 rule_links.yaml에 미리 정해 둔 조각을 꺼내고,
결과 문장은 규칙 엔진이 만든 것을 그대로 쓴다. (나중에 LLM으로 문장을 다듬더라도 판정·숫자·출처는 이 결과에서 가져온다.)
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.core.rag.glossary import Term, terms_in
from app.core.rag.index import KnowledgeBase, get_kb
from app.core.rag.schema import Chunk
from app.core.rules.engine import by_priority
from app.core.rules.models import CheckInput
from app.core.rules.reading import housing_type
from app.core.rules.result import ORDER, Finding

DISCLAIMER = ("이 결과는 받은 서류와 공공데이터로 확인할 수 있는 것만 본 것이며 법률 자문이 아닙니다. "
              "계약 당일과 잔금일에 등기부를 다시 확인하고, 중요한 결정 전에는 전문가나 상담 창구에 문의하세요.")
STALE_DAYS = 0     # 등기부를 뗀 날이 점검일보다 이만큼 넘게 앞서면 다시 떼 보라고 안내한다(당일 발급만 통과)
TYPE_RULES = ("R5", "R8")   # 주택 유형별 조각을 덧붙이는 규칙


@dataclass
class Explained:
    finding: Finding
    evidence: list[Chunk] = field(default_factory=list)
    terms: list[Term] = field(default_factory=list)


@dataclass
class BlindSpot:
    """공공데이터로는 알 수 없어 항상(또는 조건에 따라) 함께 안내하는 것."""
    key: str
    title: str
    message: str
    evidence: list[Chunk] = field(default_factory=list)


@dataclass
class Report:
    items: list[Explained]
    blind_spots: list[BlindSpot]

    @property
    def counts(self) -> dict[str, int]:
        return {s.value: sum(e.finding.status is s for e in self.items) for s in ORDER}

    def to_markdown(self) -> str:
        lines = ["## 점검 결과", " · ".join(f"{name} {n}건" for name, n in self.counts.items()), ""]
        for item in self.items:
            f = item.finding
            lines += [f"### [{f.status.value}] {f.rule_id} {f.title}", f.summary]
            lines += [f"- {d}" for d in f.details]
            if f.missing:
                lines.append(f"- 보지 못한 자료: {', '.join(f.missing)}")
            if item.terms:
                lines.append("- 용어: " + " / ".join(f"**{t.term}** {t.plain}" for t in item.terms))
            if item.evidence:
                lines.append("- 근거: " + "; ".join(c.citation for c in item.evidence))
            lines.append("")
        if self.blind_spots:
            lines.append("## 이 점검으로 알 수 없는 것")
            for spot in self.blind_spots:
                lines += [f"- **{spot.title}**: {spot.message}"
                          + (f" (근거: {'; '.join(c.citation for c in spot.evidence)})" if spot.evidence else "")]
            lines.append("")
        lines.append(f"_{DISCLAIMER}_")
        return "\n".join(lines)


def _chunks(kb: KnowledgeBase, key: str, limit: int) -> list[Chunk]:
    return [kb.by_id[i] for i in kb.rule_links.get(key, [])][:limit]


def blind_spots(inp: CheckInput, kb: KnowledgeBase | None = None, max_evidence: int = 2) -> list[BlindSpot]:
    kb = kb or get_kb()
    spots = [BlindSpot("landlord_tax_arrears", "임대인의 세금 체납",
                       "임대인이 세금을 체납했는지는 등기부에 나오지 않습니다. 임대인에게 납세증명서를 요청하거나, 임대인 동의를 받아 "
                       "국세는 세무서(홈택스), 지방세는 주민센터(위택스)에서 미납 내역을 확인하세요.")]
    if inp.ledger and housing_type(inp.ledger.main_use) == "detached_multi":
        spots.append(BlindSpot("multi_household_deposits", "다른 세입자들의 보증금",
                               "단독·다가구주택은 먼저 들어온 세입자들의 보증금이 내 보증금보다 앞설 수 있는데 등기부에는 나오지 않습니다. "
                               "확정일자 부여현황과 전입세대 확인서를 임대인 동의를 받아 확인하세요."))
    registry = inp.registry
    if registry:
        if registry.issued is None:
            message = "등기부를 뗀 날짜를 알 수 없습니다. 계약 당일과 잔금 지급 전에 새로 발급받아 다시 확인하세요."
        elif inp.today and (inp.today - registry.issued).days > STALE_DAYS:
            message = (f"이 등기부는 {registry.issued.isoformat()}에 뗀 것으로 점검일보다 {(inp.today - registry.issued).days}일 전입니다. "
                       "그 사이 권리가 바뀌었을 수 있으니 계약 당일과 잔금 지급 전에 새로 발급받아 다시 확인하세요.")
        else:
            message = "등기부는 뗀 뒤에도 바뀔 수 있습니다. 잔금 지급 전에 한 번 더 확인하세요."
        spots.append(BlindSpot("stale_registry_copy", "등기부를 뗀 뒤의 변동", message))
    for spot in spots:
        spot.evidence = _chunks(kb, spot.key, max_evidence)
    return spots


def explain(findings: list[Finding], inp: CheckInput, kb: KnowledgeBase | None = None,
            max_evidence: int = 3, max_terms: int = 3) -> Report:
    """판정 목록에 근거·용어를 붙여 화면에 보일 보고서를 만든다. 확인 필요가 맨 위에 온다."""
    kb = kb or get_kb()
    kind = housing_type(inp.ledger.main_use) if inp.ledger else None
    items = []
    for finding in by_priority(findings):
        evidence = _chunks(kb, finding.rule_id, max_evidence)
        if finding.rule_id in TYPE_RULES and kind:
            evidence += [c for c in _chunks(kb, kind, 2) if c not in evidence]
        text = " ".join([finding.summary, *finding.details])
        items.append(Explained(finding, evidence, terms_in(text)[:max_terms]))
    return Report(items, blind_spots(inp, kb))
