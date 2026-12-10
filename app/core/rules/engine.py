"""규칙 엔진. 입력(CheckInput) → R1~R10 판정(Finding) 목록. 판정은 전부 여기 파이썬 코드가 하고 LLM은 관여하지 않는다."""
from __future__ import annotations

from dataclasses import replace
from datetime import date

from app.core.rules import (r1_owner, r2_address, r3_senior, r4_restrictions, r5_residential, r6_broker,
                            r7_small_deposit, r8_guarantee, r9_listing, r10_terms)
from app.core.rules.models import CheckInput
from app.core.rules.result import ORDER, Finding

RULES = {"R1": r1_owner, "R2": r2_address, "R3": r3_senior, "R4": r4_restrictions, "R5": r5_residential,
         "R6": r6_broker, "R7": r7_small_deposit, "R8": r8_guarantee, "R9": r9_listing, "R10": r10_terms}


def run_checks(inp: CheckInput, rule_ids: list[str] | None = None) -> list[Finding]:
    """규칙 번호 순서대로 판정한다."""
    if inp.today is None:
        inp = replace(inp, today=date.today())
    return [RULES[rid].check(inp) for rid in (rule_ids or RULES)]


def by_priority(findings: list[Finding]) -> list[Finding]:
    """화면 순서: 확인 필요 → 확인 불가 → 참고 → 이상 없음 (같은 상태 안에서는 규칙 번호 순)."""
    return sorted(findings, key=lambda f: ORDER.index(f.status))
