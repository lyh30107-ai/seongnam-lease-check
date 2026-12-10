"""문의와 처리 결과(티켓)."""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.rules.models import CheckInput

KST = ZoneInfo("Asia/Seoul")

# 문의 종류
GENERAL, CHECK, DOCUMENT, URGENT, OUT_OF_SCOPE = "제도 질문", "계약 점검 요청", "서류 내용 확인", "피해·긴급", "범위 밖"
CATEGORIES = (GENERAL, CHECK, DOCUMENT, URGENT, OUT_OF_SCOPE)
# 담당자에게 넘기는 방식(검토함 화면의 세 갈래)
QUICK, NEED_INFO, EXPERT = "일반 회신 검토", "자료 보완", "전문 검토"
ROUTES = (QUICK, NEED_INFO, EXPERT)
# 처리 주체
AI, RULE, HUMAN = "AI", "규칙", "담당자"


def now() -> datetime:
    return datetime.now(KST)


@dataclass
class Inquiry:
    text: str
    case: CheckInput | None = None        # 문의에 딸린 서류에서 뽑은 값(없으면 None)
    case_id: str | None = None            # 화면에 보일 사례 번호
    received_at: datetime = field(default_factory=now)


@dataclass
class Step:
    """검토 이력 한 줄."""
    at: datetime
    actor: str        # AI / 규칙 / 담당자 이름
    action: str       # 접수, 분류, 근거 조회, 초안 작성, 초안 검사, 배정, 승인 ...
    note: str = ""

    @property
    def line(self) -> str:
        return f"{self.at.astimezone(KST):%H:%M:%S} · {self.action} · {self.actor}" + (f" · {self.note}" if self.note else "")


@dataclass
class Ticket:
    text: str
    case_id: str | None = None
    id: str = field(default_factory=lambda: f"T-{uuid.uuid4().hex[:8]}")
    received_at: datetime = field(default_factory=now)
    category: str = ""
    category_by: str = ""                 # AI / 규칙
    category_reason: str = ""
    route: str = ""
    route_reasons: list[str] = field(default_factory=list)    # 왜 그렇게 넘겼는지(규칙이 만든 문장)
    priority: bool = False                # 먼저 봐야 하는 건(피해·긴급)
    draft: str = ""                       # 회신 초안
    draft_by: str = ""                    # AI / 규칙(틀)
    citations: list[dict] = field(default_factory=list)       # [{"id": 조각 id, "label": 화면 출처 표기}]
    findings: list[dict] = field(default_factory=list)        # 점검 결과 요약 [{"rule", "title", "status", "summary"}]
    facts: list[str] = field(default_factory=list)            # 서류에서 읽은 값으로 만든 문장(서류 내용 확인)
    contacts: list[str] = field(default_factory=list)         # 함께 안내할 상담 창구
    missing: list[str] = field(default_factory=list)          # 이용자에게 더 받아야 할 자료
    problems: list[str] = field(default_factory=list)         # 초안이 코드 검사에 걸린 내용
    knowledge_gap: bool = False           # 자료에서 근거를 못 찾은 질문(지식베이스 보완 후보)
    status: str = "검토 대기"             # 검토 대기 → 승인 → 발송(모의) / 보완 요청 / 이관
    steps: list[Step] = field(default_factory=list)

    def log(self, actor: str, action: str, note: str = "") -> None:
        self.steps.append(Step(now(), actor, action, note))

    def to_dict(self) -> dict:
        data = asdict(self)
        data["received_at"] = self.received_at.isoformat()
        data["steps"] = [{**asdict(s), "at": s.at.isoformat()} for s in self.steps]
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Ticket":
        data = dict(data)
        data["received_at"] = datetime.fromisoformat(data["received_at"])
        data["steps"] = [Step(datetime.fromisoformat(s["at"]), s["actor"], s["action"], s.get("note", "")) for s in data["steps"]]
        return cls(**data)

    def to_markdown(self) -> str:
        head = f"### {self.id}" + (f" · {self.case_id}" if self.case_id else "") + (" · 먼저 확인" if self.priority else "")
        lines = [head, f"> {self.text}", "",
                 f"- 분류: **{self.category}** ({self.category_by}) — {self.category_reason}",
                 f"- 배정: **{self.route}** (규칙) — {' / '.join(self.route_reasons)}"]
        if self.findings:
            lines.append("- 점검 결과: " + ", ".join(f"{f['rule']} {f['status']}" for f in self.findings))
        if self.missing:
            lines.append("- 더 받아야 할 자료: " + ", ".join(self.missing))
        if self.problems:
            lines.append("- 초안 검사에 걸린 내용: " + "; ".join(self.problems))
        lines += ["", f"**회신 초안** ({self.draft_by})", self.draft]
        if self.citations:
            lines += ["", "**근거**"] + [f"- {c['label']}" for c in self.citations]
        if self.contacts:
            lines += ["", "**함께 안내할 창구**"] + [f"- {c}" for c in self.contacts]
        lines += ["", "**검토 이력**"] + [f"{n}. {s.line}" for n, s in enumerate(self.steps, 1)]
        return "\n".join(lines)
