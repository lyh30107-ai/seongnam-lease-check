"""Local, evidence-bound replies to supported document questions."""
from __future__ import annotations

import re
import unicodedata

from app.core.agent.models import DOCUMENT, EXPERT, NEED_INFO, QUICK, RULE, Ticket

LANGUAGES = {"ko": "한국어", "en": "English", "vi": "Tiếng Việt"}
LANG_ORDER = tuple(LANGUAGES)
GREETINGS = {"ko": ("안녕하세요.", "감사합니다.", "문의해 주셔서 감사합니다."),
             "en": ("Hello.", "Thank you."), "vi": ("Xin chào.", "Cảm ơn bạn.")}
TOPICS = {"deposit": "보증금", "down_payment": "계약금", "name": "기명 정정",
          "cancel": "말소 대상", "cap": "존속 채권최고액"}
# Full-question matching leaves extra conditions and mixed requests for human review.
QUESTIONS = {
    "ko": [
        (r"(?:임대차)?보증금(?:이|은|을)? (?:얼마(?:인가요|예요|인가|로 읽었나요)|확인해 주세요)", "deposit"),
        (r"계약금(?:이|은|을)? (?:얼마(?:인가요|예요|로 읽었나요)|확인해 주세요)", "down_payment"),
        (r"(?:계약서의? )?보증금(?:과|이랑) 계약금(?:을|은|이)? (?:각각 )?얼마(?:인가요|로 읽었나요)", "deposit down_payment"),
        (r"(?:정정된 )?임대인 이름(?:이|을|은)? (?:무엇인가요|확인해 주세요)", "name"),
        (r"(?:남은|존속하는) 채권최고액(?:은|이)? 얼마인가요", "cap"),
        (r"(을구|갑구) (\d+)번(?:이|은) (?:(?:어느|몇) 번을|무엇을|뭘) 말소했나요", "cancel"),
        (r"(을구|갑구) (\d+)번(?:이|은) 몇 번을 말소했고 남은 채권최고액은 얼마인가요", "cancel cap"),
    ],
    "en": [
        (r"(?:what is|what's|what was|how much is|how much was|please confirm) (?:my |the )?(?:lease |rental |security )?deposit(?: amount)?(?: in (?:my|the) (?:lease|contract))?", "deposit"),
        (r"(?:what is|what's|how much is|please confirm) (?:my |the )?(?:down payment|downpayment|contract payment)", "down_payment"),
        (r"(?:what are|how much are|please confirm) (?:my |the )?(?:lease |security |rental )?deposit and (?:the )?down payment(?: amounts)?", "deposit down_payment"),
        (r"(?:what is|what's|please confirm) (?:the )?(?:corrected landlord'?s? name|landlord'?s? corrected name|landlord'?s? name)", "name"),
        (r"(?:what is|what's|how much is) the remaining (?:maximum secured amount|mortgage cap|secured amount)", "cap"),
        (r"which entry (?:does|did) entry (\d+) in section (a|b) cancel", "cancel"),
        (r"which entry (?:does|did) entry (\d+) in section (a|b) cancel and (?:what is|what's) the remaining (?:mortgage cap|maximum secured amount)", "cancel cap"),
    ],
    "vi": [
        (r"(?:xin cho biet )?(?:tien dat coc|tien coc|tien dat coc thue nha)(?: cua toi)? (?:la )?bao nhieu", "deposit"),
        (r"(?:khoan|so tien|tien) (?:thanh toan khi ky hop dong|tra truoc)(?: cua toi)? (?:la )?bao nhieu", "down_payment"),
        (r"tien dat coc va khoan (?:tra truoc|thanh toan khi ky hop dong) (?:la )?bao nhieu", "deposit down_payment"),
        (r"ten (?:cua )?(?:chu nha|ben cho thue)(?: sau khi (?:sua|dinh chinh))? la gi", "name"),
        (r"(?:so tien|muc) bao dam toi da con lai (?:la )?bao nhieu", "cap"),
        (r"muc (?:so )?(\d+) (?:o|trong) phan (a|b) (?:da )?xoa muc nao", "cancel"),
        (r"muc (?:so )?(\d+) (?:o|trong) phan (a|b) (?:da )?xoa muc nao va (?:so tien|muc) bao dam toi da con lai (?:la )?bao nhieu", "cancel cap"),
    ]
}
SAMPLES = {
    "ko": ("보증금과 계약금은 각각 얼마인가요?", "임대인 이름을 확인해 주세요.", "을구 3번은 몇 번을 말소했나요?", "갑구 6번은 몇 번을 말소했나요?", "보증금은 얼마인가요?"),
    "en": ("What are the security deposit and down payment?", "What is the landlord’s corrected name?", "Which entry did entry 3 in section B cancel and what is the remaining mortgage cap?", "Which entry did entry 6 in section A cancel?", "How much is the deposit?"),
    "vi": ("Tiền đặt cọc và khoản trả trước là bao nhiêu?", "Tên chủ nhà sau khi đính chính là gì?", "Mục số 3 trong phần B đã xóa mục nào và số tiền bảo đảm tối đa còn lại là bao nhiêu?", "Mục số 6 trong phần A đã xóa mục nào?", "Tiền đặt cọc là bao nhiêu?"),
}
SUPPORTED_CASES = ("CASE-01", "CASE-02", "CASE-03", "REAL-01", "CASE-06")
TEXT = {
    "scope": ("담당자가 문의 범위를 확인한 후 안내하겠습니다.",
              "A reviewer will check the scope of your question before replying.",
              "Nhân viên sẽ xác minh nội dung câu hỏi trước khi trả lời."),
    "missing": ("요청 항목이 보이는 문서의 해당 쪽을 개인정보를 가려 보내 주세요.",
                "Please provide the page showing the requested item, with personal information covered.",
                "Vui lòng gửi trang có thông tin cần kiểm tra và che thông tin cá nhân."),
    "conflict": ("원문 판독이 엇갈려 담당자가 등기 내용을 추가로 검토합니다.",
                 "The readings of the document differ. A specialist will review the entries.",
                 "Các kết quả đọc tài liệu khác nhau. Chuyên viên sẽ kiểm tra lại các mục đăng ký."),
    "deposit": ("계약서의 임대차보증금은 {v:,}원입니다.", "The lease deposit is KRW {v:,}.", "Tiền đặt cọc thuê nhà là {v:,} KRW."),
    "down_payment": ("계약서의 계약금은 {v:,}원입니다.", "The down payment is KRW {v:,}.", "Khoản thanh toán khi ký hợp đồng là {v:,} KRW."),
    "name": ("계약서와 등기부에서 처음 읽은 이름은 {old}이며 원문 대조 후 {v}로 정정했습니다.",
             "The name was first read as {old} in both documents. After checking the originals, the user confirmed {v}.",
             "Tên trong hai tài liệu ban đầu được đọc là {old}. Sau khi đối chiếu bản gốc, người dùng xác nhận tên là {v}."),
    "cancel": ("등기부 을구 {rank}번은 {target}번을 말소한 기재입니다.",
               "In section B of the register, entry {rank} records the cancellation of entry {target}.",
               "Trong phần B của sổ đăng ký, mục {rank} ghi việc xóa mục {target}."),
    "cap": ("등기부 을구 {rank}번에 남은 채권최고액은 {v:,}원입니다.",
            "The remaining maximum secured amount in section B, entry {rank}, is KRW {v:,}.",
            "Số tiền bảo đảm tối đa còn lại ở mục {rank}, phần B, là {v:,} KRW."),
}


def folded(text):
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'").replace("đ", "d")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return " ".join(unicodedata.normalize("NFC", text).strip().rstrip(".?!").split())


def question_fields(text, language):
    for pattern, topics in QUESTIONS[language]:
        match = re.fullmatch(pattern, folded(text))
        if match:
            groups = match.groups()
            if not groups:
                return topics.split(), None
            section, rank = groups if language == "ko" else ({"a": "갑구", "b": "을구"}[groups[1]], groups[0])
            return topics.split(), (section, int(rank))
    return [], None


def reply_plan(case, text, language):
    from app.core.agent.review_checks import issues
    if language not in LANGUAGES or not text.strip() or len(text) > 500:
        raise ValueError("지원 언어와 1~500자 문의를 입력하세요.")
    col = LANG_ORDER.index(language)
    topics, rank = question_fields(text, language)
    def pending(route, key, reason, rows=()):
        return {"route": route, "reason": reason, "message": TEXT[key][col], "sentences": [],
                "ids": [r["evidence_id"] for r in rows]}
    if not topics:
        return pending(NEED_INFO, "scope", "문의 범위 확인")
    rows = case["evidence"]
    available = {r["field"]: r for r in rows}
    if rank:
        related = [r for r in rows if (r["section"], r["rank"]) == rank]
        if related and case["route"]["queue"] == "specialist_review" and "cancel" in topics:
            return pending(EXPERT, "conflict", "원문 판독에 전문 검토가 필요합니다.", rows)
        if not any(r["field"] == "cancellation_target" for r in related):
            return pending(NEED_INFO, "missing", "요청한 구·순위 근거가 부족합니다.")
    fields = {"deposit": ("deposit",), "down_payment": ("down_payment",),
              "name": ("original_name", "lessor_name", "correction_event"),
              "cancel": ("cancellation_target", "cancelled_target_row"), "cap": ("remaining_max_claim",)}
    if any(f not in available for topic in topics for f in fields[topic]):
        return pending(NEED_INFO, "missing", " · ".join(TOPICS[t] for t in topics) + " 근거 보완")
    if issues(case) or case["route"]["queue"] != "general":
        return pending(EXPERT, "conflict", "원문 판독에 전문 검토가 필요합니다.", rows)
    if not case["validation"].get("ok"):
        return pending(EXPERT, "scope", "원문 인용 검사 확인 필요")
    sentences = []
    for topic in topics:
        selected = [r for r in rows if r["field"] in fields[topic]]
        if topic == "name":
            values = {"old": available["original_name"]["normalized_value"], "v": available["lessor_name"]["normalized_value"]}
        elif topic == "cancel":
            row = available["cancellation_target"]
            values = {"rank": row["rank"], "target": row["normalized_value"]}
        elif topic == "cap":
            row = available["remaining_max_claim"]
            values = {"rank": row["rank"], "v": row["normalized_value"]}
            selected = rows  # the remaining total depends on the other mortgage and its cancellation
        else:
            values = {"v": available[topic]["normalized_value"]}
        sentences.append({"sentence": TEXT[topic][col].format(**values), "ko": TEXT[topic][0].format(**values),
                          "evidence_ids": [r["evidence_id"] for r in selected]})
    ids = list(dict.fromkeys(e for s in sentences for e in s["evidence_ids"]))
    return {"route": QUICK, "reason": " · ".join(TOPICS[t] for t in topics),
            "sentences": sentences, "message": "", "ids": ids}


def new_ticket(case, text, language):
    from app.core.agent.saved_cases import handoff_summary
    plan = reply_plan(case, text, language)
    t = Ticket(text.strip(), case_id=case["case_id"], language=language, source_version=case["version"],
               category=DOCUMENT, category_by=RULE, category_reason=plan["reason"],
               route=plan["route"], route_reasons=[plan["reason"]], priority=plan["route"] == EXPERT)
    if t.route == QUICK:
        t.draft = "\n".join(s["sentence"] for s in plan["sentences"])
        t.draft_by = "다국어 서식"
    elif t.route == NEED_INFO:
        t.missing = [plan["message"]]
    else:
        t.handoff_note = handoff_summary(t, case)
    t.log(RULE, "다국어 문의 접수", f"{LANGUAGES[language]} · {plan['reason']} · {t.route}")
    return t


def display_case(ticket, case):
    if not ticket.language:
        return case
    plan = reply_plan(case, ticket.text, ticket.language)
    return {**case, "evidence": [r for r in case["evidence"] if r["evidence_id"] in plan["ids"]],
            "draft": {"sentences": plan["sentences"]}, "model_draft": None, "language_plan": plan}
