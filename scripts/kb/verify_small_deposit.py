"""소액임차인 기준 연혁표(app/data/reference/small_deposit_periods.yaml)를 원본 PDF와 대조한다.

실행: python -m scripts.kb.verify_small_deposit
07번 PDF(시행령 연혁)를 판별로 나누고, 표의 각 구간이 가리키는 판의 조문 안에
'지역 구분 + 금액'이 원문 표기로 들어 있는지 본다(띄어쓰기는 무시).
금액이 바뀐 판이 표에서 빠지지 않았는지, 구간마다 부칙 경과조치가 있는지도 본다.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import yaml

RAW = Path("app/data/knowledge/raw/07_주택임대차보호법_시행령_연혁_부칙.pdf")
TABLE = Path("app/data/reference/small_deposit_periods.yaml")
VERSION = re.compile(r"\n주택임대차보호법 ?시행령\n(?=시행 )")
HEAD = re.compile(r"시행 (\d{4})\.(\d{2})\.(\d{2})\. \| (대통령령 제\d+호)")
PRIORITY_TITLE = ("보증금중일정액의범위", "소액보증금의범위")
TENANT_TITLE = ("우선변제를받을임차인의범위",)


def squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def won_text(amount: int, old_style: bool) -> str:
    """금액을 그 시기 조문의 표기로 바꾼다. 2001년 전: 1,200만원 / 그 뒤: 1억4천500만원."""
    man = amount // 10000
    if old_style:
        return f"{man:,}만원"
    eok, rest = divmod(man, 10000)
    cheon, below = divmod(rest, 1000)
    text = (f"{eok}억" if eok else "") + (f"{cheon}천" if cheon else "") + (f"{below}" if below else "")
    return text + ("만원" if rest else "원")


def versions() -> list[dict]:
    text = subprocess.run(["pdftotext", str(RAW), "-"], capture_output=True, text=True, check=True).stdout
    text = re.sub(r"\n\d+\n", "\n", text.replace("\f", "\n"))
    found = []
    for part in VERSION.split(text)[1:]:
        m = HEAD.match(part)
        main = re.split(r"\n부칙\n|\n부 칙", part, maxsplit=1)[0]
        articles = {}
        for a in re.finditer(r"\n(제\d+조(?:의\d+)?) ?\(([^)]*)\)(.*?)(?=\n제\d+조(?:의\d+)?[ (]|\Z)", main, flags=re.S):
            articles[squash(a[2])] = squash(a[3])
        found.append(dict(start="-".join(m.groups()[:3]), decree=m[4], articles=articles, text=part))
    return sorted(found, key=lambda v: v["start"])


def article(version: dict, titles: tuple[str, ...]) -> str:
    return next((body for title, body in version["articles"].items() if title.startswith(titles)), "")


def figures(version: dict) -> tuple[str, str]:
    """금액이 바뀌었는지 볼 지문: 제1항(금액이 있는 부분)만 본다."""
    priority = article(version, PRIORITY_TITLE).split("②")[0]
    tenant = article(version, TENANT_TITLE)
    strip = lambda s: re.sub(r"<개정[^>]*>|\[[^\]]*\]|「|」|[^0-9억천만원,:]", "", s)
    return strip(priority), strip(tenant)


def main() -> int:
    table = yaml.safe_load(TABLE.read_text(encoding="utf-8"))
    all_versions = versions()
    by_decree = {v["decree"]: v for v in all_versions}
    problems, checked = [], 0

    for period in table["periods"]:
        version = by_decree.get(period["decree"])
        if not version or version["start"] != period["from"]:
            problems.append(f"{period['from']} {period['decree']}: 원본에 그 시행일·호수의 판이 없다")
            continue
        old_style = period["from"] < "2001-09-15"
        priority_art = article(version, PRIORITY_TITLE)
        tenant_art = article(version, TENANT_TITLE) or priority_art   # 1984·1987년 판은 한 조에 같이 있다
        for tier in period["tiers"]:
            for name, body in (("priority", priority_art), ("tenant_max", tenant_art)):
                amount = won_text(tier[name], old_style)
                wanted = squash(tier["region"]) + ("에서는" + amount + "이하" if old_style else ":" + amount)
                checked += 1
                if wanted not in body:
                    problems.append(f"{period['from']} {tier['key']} {name}: 원문에서 '{tier['region']} … {amount}'을 찾지 못함")
        if period["seongnam"] not in {t["key"] for t in period["tiers"]}:
            problems.append(f"{period['from']}: seongnam 값 {period['seongnam']!r}에 해당하는 tier가 없다")

    # 구간이 바뀔 때마다 "시행 전에 담보물권을 취득한 자에게는 종전의 규정" 부칙이 있는지 (현행 판의 부칙 모음에서 본다)
    addenda = {}
    for block in re.split(r"\n(?=부칙 ?(?:\([^\n]*\) ?)?<제\d+호)", all_versions[-1]["text"])[1:]:
        if m := re.match(r"부칙 ?(?:\([^\n]*\) ?)?<제(\d+)호", block):
            addenda[m[1]] = squash(block)
    for period in table["periods"][1:]:
        number = re.search(r"\d+", period["decree"])[0]
        has_clause = "담보물권을취득한자" in addenda.get(number, "")
        if has_clause == bool(period.get("no_transition_clause")):
            problems.append(f"{period['from']} {period['decree']}: 부칙 경과조치 유무가 표의 표시와 다르다 (원본: {'있음' if has_clause else '없음'})")

    # 금액이 바뀐 판이 표에 모두 있는지
    starts = {p["from"] for p in table["periods"]}
    previous = None
    for version in all_versions:
        now = figures(version)
        if now != previous and version["start"] not in starts:
            problems.append(f"{version['start']} {version['decree']}: 금액 조문이 앞 판과 다른데 표에 구간이 없다")
        previous = now

    print(f"원본 판 {len(all_versions)}개, 표 구간 {len(table['periods'])}개, 대조한 금액 {checked}개, 문제 {len(problems)}개")
    for line in problems:
        print("  -", line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
