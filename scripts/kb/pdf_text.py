"""법령 PDF(국가법령정보센터 원문을 다시 조판한 사본)에서 문단 단위 글을 꺼낸다.

이 사본들은 한 줄이 꽉 차면 글자 단위로 줄을 바꾸는데, 줄이 바뀐 자리에
띄어쓰기가 있었는지는 글자 레이어에 일부만 남아 있다(줄 끝이나 다음 줄 앞의 공백).
남아 있지 않은 자리는 같은 문서들의 줄 안쪽 글에서 배운 띄어쓰기 통계로 판단한다.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import pdfplumber
from kiwipiepy import Kiwi

LINE_PITCH = 17.0        # 같은 문단 안의 줄 간격 상한 (pt)
FULL_WIDTH_X1 = 500.0    # 이보다 오른쪽에서 끝난 줄은 '꽉 찬 줄'로 본다
PAGE_NO_SIZE = 8.5       # 쪽번호 글자 크기 상한

# 새 문단이 시작되는 줄 머리 (쪽이 바뀌는 자리에서만 쓴다)
UNIT_START = re.compile(
    r"^(제\d+조(의\d+)?(\(|\s*$)|[①-⑳]|\d+\.\s|[가-하]\.\s|\[|부칙|별표|<\d+>)"
)


@dataclass
class Line:
    page: int
    top: float
    x1: float
    size: float
    text: str            # 앞뒤 공백을 지우지 않은 원문


def read_lines(pdf_path: str | Path) -> list[Line]:
    lines: list[Line] = []
    with pdfplumber.open(pdf_path) as pdf:
        for pno, page in enumerate(pdf.pages):
            rows: dict[int, list[dict]] = defaultdict(list)
            for ch in page.chars:
                rows[round(ch["top"])].append(ch)
            for top in sorted(rows):
                chars = sorted(rows[top], key=lambda c: c["x0"])
                text = "".join(c["text"] for c in chars)
                size = round(chars[0]["size"], 1)
                if size <= PAGE_NO_SIZE and text.strip().isdigit():
                    continue  # 쪽번호
                lines.append(Line(pno, top, chars[-1]["x1"], size, text))
    return lines


def split_paragraphs(lines: list[Line]) -> list[list[Line]]:
    """줄 간격으로 문단을 묶는다. 쪽이 바뀌면 줄 머리 모양으로 이어짐을 판단한다."""
    paragraphs: list[list[Line]] = []
    for line in lines:
        if not paragraphs:
            paragraphs.append([line])
            continue
        prev = paragraphs[-1][-1]
        if line.size != prev.size:
            same = False
        elif line.page == prev.page:
            same = line.top - prev.top <= LINE_PITCH
        else:
            same = prev.x1 >= FULL_WIDTH_X1 and not UNIT_START.match(line.text.lstrip())
        if same:
            paragraphs[-1].append(line)
        else:
            paragraphs.append([line])
    return paragraphs


class SpacingModel:
    """줄바꿈 자리에 띄어쓰기가 있었는지 판단한다.

    형태소 쌍 (왼쪽, 오른쪽)이 줄 안쪽에서 붙어 나온 횟수와 떨어져 나온 횟수를 세어 두고,
    구체적인 쌍부터 품사 쌍까지 차례로 물러나며 다수결로 정한다.
    """

    LEVELS = 4

    def __init__(self, kiwi: Kiwi | None = None):
        self.kiwi = kiwi or Kiwi()
        self.counts = [defaultdict(lambda: [0, 0]) for _ in range(self.LEVELS)]
        self.vocab: Counter[str] = Counter()

    @staticmethod
    def _keys(left, right):
        return (
            (left.form, right.form),
            (left.tag, right.form),
            (left.form, right.tag),
            (left.tag, right.tag),
        )

    def fit(self, texts: list[str]) -> "SpacingModel":
        for text in texts:
            text = text.strip()
            self.vocab.update(text.split()[1:-1])   # 줄의 첫·끝 어절은 줄바꿈으로 잘린 토막일 수 있어 세지 않는다
            tokens = self.kiwi.tokenize(text)
            for left, right in zip(tokens, tokens[1:]):
                end = left.start + left.len
                if right.start < end:
                    continue  # 축약형처럼 겹치는 형태소
                spaced = int(right.start > end)
                for level, key in enumerate(self._keys(left, right)):
                    self.counts[level][key][spaced] += 1
        return self

    def needs_space(self, left_text: str, right_text: str) -> bool:
        left_text, right_text = left_text.rstrip(), right_text.lstrip()
        if not left_text or not right_text:
            return False
        left_word, right_word = left_text.split()[-1], right_text.split()[0]
        # 붙인 어절이 줄 안쪽에 그대로 나온 적이 있고, 나눈 쪽은 없으면 붙인다
        joined = left_word + right_word
        if self.vocab[joined] and not (self.vocab[left_word] and self.vocab[right_word]):
            return False
        ctx_left = " ".join(left_text.split()[-4:])
        ctx_right = " ".join(right_text.split()[:4])
        pos = len(ctx_left)
        tokens = self.kiwi.tokenize(ctx_left + ctx_right)
        if any(t.start < pos < t.start + t.len for t in tokens):
            return False  # 한 형태소의 가운데
        if any(t.len == 0 and t.start == pos for t in tokens):
            return False  # '"조정위원회"|라'처럼 생략된 '이'가 끼는 자리: 뒤가 조사·어미라 붙인다
        left = next((t for t in reversed(tokens) if t.start + t.len == pos), None)
        right = next((t for t in tokens if t.start == pos), None)
        if left is None or right is None:
            return False
        for level, key in enumerate(self._keys(left, right)):
            joined_n, spaced_n = self.counts[level].get(key, (0, 0))
            if joined_n + spaced_n >= (1 if level == 0 else 3) and joined_n != spaced_n:
                return spaced_n > joined_n
        return False


def join_lines(lines: list[Line], model: SpacingModel) -> str:
    """한 문단의 줄들을 하나의 글로 잇는다."""
    out = lines[0].text
    for line in lines[1:]:
        if out.endswith(" ") or line.text.startswith(" "):
            out = out.rstrip() + " " + line.text.lstrip()   # 공백이 글자 레이어에 남은 경우
        elif model.needs_space(out, line.text):
            out = out + " " + line.text
        else:
            out = out + line.text
    return re.sub(r"\s+", " ", out).strip()
