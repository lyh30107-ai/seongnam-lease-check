"""규칙 엔진(R1~R10). 숫자 판단은 전부 여기 파이썬 코드가 한다.

쓰는 법:
    from app.core.rules import CheckInput, run_checks
    from app.core.rag.explain import explain

    inp = CheckInput.from_dict(data)          # 입력 형식은 models.py, 예시는 tests/fixtures/sample_case.json
    findings = run_checks(inp)                # R1~R10 판정
    report = explain(findings, inp)           # 근거·용어·사각지대를 붙인 보고서 (report.to_markdown())
"""
from app.core.rules.engine import RULES, by_priority, run_checks
from app.core.rules.models import CheckInput
from app.core.rules.result import Finding, Status

__all__ = ["RULES", "CheckInput", "Finding", "Status", "by_priority", "run_checks"]
