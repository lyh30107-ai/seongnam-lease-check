"""채팅 모델 호출을 한곳에 둔다. 분류(agent/classify.py)와 답변 생성(rag/answer.py)이 같이 쓴다.

모델마다 받는 옵션이 다르다. gpt-5.4-mini는 temperature=0을 받지만 gpt-6.2-astra는 기본값만 받아 400 오류를 낸다.
그래서 먼저 temperature=0으로 부르고, 그 옵션 때문에 거절되면 옵션 없이 다시 부른다. 거절한 모델은 기억해 두 번 묻지 않는다.
"""
from __future__ import annotations

try:
    from openai import BadRequestError
except ImportError:              # openai 패키지가 없으면 이 함수는 불리지 않는다
    BadRequestError = ()

_NO_TEMPERATURE: set[str] = set()


def complete(client, model: str, messages: list[dict], response_format: dict) -> str:
    """모델의 답 글(JSON 문자열)을 돌려준다."""
    kwargs = {"model": model, "messages": messages, "response_format": response_format}
    if model not in _NO_TEMPERATURE:
        try:
            response = client.chat.completions.create(temperature=0, **kwargs)
            return response.choices[0].message.content
        except BadRequestError as error:
            if "temperature" not in str(error):
                raise
            _NO_TEMPERATURE.add(model)
    response = client.chat.completions.create(**kwargs)
    return response.choices[0].message.content
