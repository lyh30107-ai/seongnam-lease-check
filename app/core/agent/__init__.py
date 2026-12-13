"""문의 처리 에이전트. 이용자 문의 하나를 받아 분류하고, 회신 초안을 만들고, 담당자에게 어떻게 넘길지 정한다.

쓰는 법:
    from app.core.agent import handle, Store

    ticket = handle("확정일자는 어디서 받아요?")            # 서류가 딸린 문의면 case=CheckInput
    store = Store("tickets.db"); store.save(ticket)
    from app.core.agent.review_checks import review_token
    # 담당자가 이 티켓 버전의 근거와 초안을 확인한 뒤 승인한다.
    store.act(ticket.id, "승인", actor="담당자 김운영", confirmed_version=review_token(ticket))

누가 무엇을 하는지:
    분류            AI(답변 모델). 긴급 낱말은 규칙이 한 번 더 본다. 모델을 못 쓰면 규칙만으로 분류한다.
    초안            제도 질문은 AI가 자료만 보고 쓰고 코드가 검사한다. 점검 요청은 규칙 엔진(R1~R10) 결과를 틀에 넣는다.
    넘김 판단       규칙. AI가 정하지 않는다(pipeline.decide_route).
    승인·수정·발송  담당자. 에이전트는 발송하지 않는다.
"""
from app.core.agent.models import Inquiry, Step, Ticket
from app.core.agent.pipeline import handle
from app.core.agent.store import Store

__all__ = ["Inquiry", "Step", "Store", "Ticket", "handle"]
