"""손으로 옮긴 문서(manual/*.yaml)의 글이 원본 PDF에 실제로 있는지 대조한다.

실행: python -m scripts.kb.verify_manual        (원본 PDF가 app/data/knowledge/raw/에 있어야 한다)

방법: 공백을 모두 지운 원본 글에서, 조각의 글을 문장부호로 자른 토막(6자 이상)을 하나씩 찾는다.
공백을 지우고 비교하므로 띄어쓰기 차이는 잡지 못한다. 오탈자·빠진 숫자·잘못 옮긴 문장을 잡는 용도다.
"불일치"가 곧 오류는 아니다. 표를 한 줄로 풀어 적은 곳처럼 원본과 글자 순서가 달라진 곳도 걸린다.
YAML 맨 위 own_labels에 적은 말(옮기면서 덧붙인 표지·주석)은 비교에서 뺀다.
"""
from __future__ import annotations

import logging
import re
import subprocess
import sys
from pathlib import Path

import pdfplumber
import yaml

logging.getLogger("pdfminer").setLevel(logging.ERROR)   # 글꼴 정보 경고는 대조와 무관하다

KB = Path("app/data/knowledge")
MIN_FRAGMENT = 6
SAME_CHARS = str.maketrans({
    "․": "·", "‧": "·", "･": "·", "ㆍ": "·", "ᆞ": "·", "⋅": "·", "∙": "·",
    "’": "'", "‘": "'", "“": '"', "”": '"', "［": "[", "］": "]", "－": "-", "–": "-", "—": "-",
    "q": "□",   # 표준계약서 PDF는 네모 칸이 글꼴 문제로 q로 뽑힌다
})
SPLIT = re.compile(r"""[|,.()\[\]:□"'<>]|>>|/| - """)


def squash(text: str) -> str:
    return re.sub(r"[\s_]+", "", text).translate(SAME_CHARS)


def pdf_text(path: Path) -> str:
    """글 뽑는 방식마다 줄 순서가 달라서, 네 가지 결과를 모두 이어 붙여 찾는다."""
    outs = [
        subprocess.run(["pdftotext", *opt, str(path), "-"], capture_output=True, text=True).stdout
        for opt in ([], ["-layout"], ["-raw"])
    ]
    with pdfplumber.open(path) as pdf:
        outs.append("".join(page.extract_text() or "" for page in pdf.pages))
    return "".join(squash(o) for o in outs)


def found(fragment: str, source: str) -> bool:
    if fragment in source:
        return True
    grams = [fragment[i:i + 5] for i in range(len(fragment) - 4)]
    return sum(g in source for g in grams) / len(grams) >= 0.8   # 줄 순서가 섞인 곳은 대부분만 맞아도 통과


def check(doc: dict) -> tuple[int, list[str]]:
    data = yaml.safe_load((KB / "manual" / doc["file"]).read_text(encoding="utf-8"))
    source = pdf_text(KB / "raw" / doc["raw"])
    own = sorted(data.get("own_labels") or [], key=len, reverse=True)
    total, missing = 0, []
    for chunk in data["chunks"]:
        for line in chunk["text"].splitlines():
            for label in own:
                line = line.replace(label, "|")
            for raw_fragment in SPLIT.split(line):
                fragment = squash(raw_fragment)
                if len(fragment) < MIN_FRAGMENT:
                    continue
                total += 1
                if not found(fragment, source):
                    missing.append(f"[{chunk['id']}] {raw_fragment.strip()}")
    return total, missing


def main() -> int:
    registry = yaml.safe_load((KB / "registry.yaml").read_text(encoding="utf-8"))
    for doc in registry["documents"]:
        if doc.get("parser") != "manual" or not doc.get("raw"):
            continue
        if not (KB / "raw" / doc["raw"]).exists():
            print(f"{doc['id']:<12} 원본 없음: raw/{doc['raw']}")
            continue
        total, missing = check(doc)
        print(f"{doc['id']:<12} {total - len(missing)}/{total} 토막 일치")
        for line in missing:
            print(f"    불일치: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
