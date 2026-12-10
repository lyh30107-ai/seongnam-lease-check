"""법령 PDF → 조 단위 조각.

본문은 조 하나가 조각 하나이고, 긴 조는 항 단위로 묶어 나눈다.
부칙은 이 법령 자체의 개정 부칙 중 적용례·경과조치가 있는 것만 넣는다
(타법개정 부칙과 시행일만 있는 부칙은 검색 잡음이 된다).
"""
from __future__ import annotations

import re
from pathlib import Path

from app.core.rag.schema import Chunk
from scripts.kb.pdf_text import Line, SpacingModel, join_lines, read_lines, split_paragraphs

BODY_SIZE, SECTION_SIZE, TITLE_SIZE, META_SIZE = 10.5, 14.0, 21.0, 9.0
MAX_CHARS = 1200      # 이보다 긴 조는 나눈다
PACK_CHARS = 900      # 나눌 때 한 조각의 목표 길이
MIN_TAIL_CHARS = 300  # 마지막 조각이 이보다 짧으면 앞 조각에 붙인다
APPENDIX_MARK = "별표 및 서식 원문 링크"

ARTICLE = re.compile(r"^제(\d+)조(?:의(\d+))?(?:\(([^)]*)\)\s*(.*)|\s*)$")
DELETED = re.compile(r"^제\d+조(?:의\d+)?\s*삭제\s*<")   # "제27조 삭제 <2014.1.28>"
ADDENDUM = re.compile(r"^부칙(?:\((.+)\))?\s*<제(\d+)호,\s*([\d.]+)>\s*$")
CLAUSE = re.compile(r"^([①-⑳])")
AMEND_TAG = re.compile(r"<(?:개정|신설|단서 생략)[^>]*>|\[[^\]]*(?:개정|신설|이동|삭제)[^\]]*\]")
HANJA = re.compile(r"\([一-鿿]+\)")
SUBSTANTIVE_ADDENDUM = ("적용례", "경과조치", "특례")


def body_lines(pdf_path: str | Path) -> tuple[dict, list[Line]]:
    """머리글 정보와 본문 줄(별표 링크 쪽 이전까지)을 돌려준다."""
    lines = read_lines(pdf_path)
    header = {"title": "", "meta": []}
    body: list[Line] = []
    for line in lines:
        text = line.text.strip()
        if text.startswith(APPENDIX_MARK):
            break
        if line.page == 0 and line.size == TITLE_SIZE:
            header["title"] += text
        elif line.page == 0 and line.size == META_SIZE:
            header["meta"].append(text)
        elif line.size in (BODY_SIZE, SECTION_SIZE):
            body.append(line)
    return header, body


def parse_header(header: dict) -> dict:
    meta = " ".join(header["meta"])
    info = {"title": header["title"]}
    if m := re.search(r"시행 (\d{4})\.(\d{2})\.(\d{2})", meta):
        info["effective_date"] = "-".join(m.groups())
    if m := re.search(r"(법률|대통령령|대법원규칙|\S+령) 제(\d+)호", meta):
        info["law_no"] = f"{m[1]} 제{m[2]}호"
    if m := re.search(r"https?://\S+", meta):
        info["url"] = m[0]
    return info


def clean_for_search(text: str) -> str:
    return re.sub(r"\s+", " ", HANJA.sub("", AMEND_TAG.sub("", text))).strip()


def pack_paragraphs(paragraphs: list[str]) -> list[list[str]]:
    """항(①②…) 경계에서만 잘라 PACK_CHARS 안팎으로 묶는다."""
    blocks: list[list[str]] = []
    for para in paragraphs:
        if CLAUSE.match(para) or not blocks:
            blocks.append([para])
        else:
            blocks[-1].append(para)      # 호·목·개정 표시는 앞 항에 붙인다
    groups: list[list[str]] = []
    size = 0
    for block in blocks:
        block_size = sum(len(p) for p in block)
        if groups and size + block_size <= PACK_CHARS:
            groups[-1].extend(block)
            size += block_size
        else:
            groups.append(list(block))
            size = block_size
    if len(groups) > 1 and sum(len(p) for p in groups[-1]) < MIN_TAIL_CHARS:
        groups[-2].extend(groups.pop())     # 짧은 꼬리 조각은 앞 조각에 붙인다
    return groups


def clause_range(paragraphs: list[str]) -> str:
    marks = [m[1] for p in paragraphs if (m := CLAUSE.match(p))]
    if not marks:
        return ""
    numbers = [ord(m) - ord("①") + 1 for m in marks]
    return f" 제{numbers[0]}항" if len(numbers) == 1 else f" 제{numbers[0]}항~제{numbers[-1]}항"


def parse_law(pdf_path: str | Path, doc: dict, model: SpacingModel) -> list[Chunk]:
    header, lines = body_lines(pdf_path)
    info = parse_header(header)
    law = doc.get("title") or info["title"]
    common = dict(
        doc_id=doc["id"], tier=doc["tier"], source=law,
        effective_date=doc.get("effective_date") or info.get("effective_date"),
        url=doc.get("url") or info.get("url"), note=doc.get("note"),
    )

    # 1) 문단을 조·부칙 단위로 모은다
    units: list[dict] = []
    in_addenda = False
    current_addendum: dict | None = None
    for para_lines in split_paragraphs(lines):
        text = join_lines(para_lines, model)
        if para_lines[0].size == SECTION_SIZE:
            in_addenda = text.startswith("부칙")
            continue
        if in_addenda:
            if m := ADDENDUM.match(text):
                current_addendum = dict(kind="부칙", other_law=m[1], number=m[2], date=m[3], paras=[])
                units.append(current_addendum)
            elif current_addendum is not None:
                current_addendum["paras"].append(text)
            continue
        if DELETED.match(text):
            units.append(dict(kind="조문", no="", key="", title="", paras=[]))   # 제목이 없어 아래에서 버려진다
            continue
        if m := ARTICLE.match(text):
            no = f"제{m[1]}조" + (f"의{m[2]}" if m[2] else "")
            key = m[1] + (f"-{m[2]}" if m[2] else "")
            units.append(dict(kind="조문", no=no, key=key, title=m[3] or "", paras=[m[4]] if m[4] else []))
        elif units:
            units[-1]["paras"].append(text)

    # 1-2) registry에 articles가 있으면 그 조만, addenda가 있으면 그 부칙만 남긴다
    if "articles" in doc:
        wanted = {str(a) for a in doc["articles"]}
        wanted_addenda = {str(a) for a in doc.get("addenda", [])}
        present = {u["key"] for u in units if u["kind"] == "조문"}
        if wanted - present:
            raise ValueError(f"{doc['id']}: registry의 articles에 있지만 문서에 없는 조 {sorted(wanted - present)}")
        units = [u for u in units
                 if (u["kind"] == "조문" and u["key"] in wanted) or (u["kind"] == "부칙" and u["number"] in wanted_addenda)]

    # 2) 조각으로 만든다
    chunks: list[Chunk] = []
    for unit in units:
        if unit["kind"] == "조문":
            body = [p for p in unit["paras"] if clean_for_search(p)]
            if not unit["title"] or not body:
                continue                                  # 이동·삭제된 조
            heading = f"{unit['no']}({unit['title']})"
            base_id = f"{doc['id']}-{unit['key']}"
            locator, title = unit["no"], unit["title"]
        else:
            if unit["other_law"] or not any(w in " ".join(unit["paras"]) for w in SUBSTANTIVE_ADDENDUM):
                continue
            heading = f"부칙 <제{unit['number']}호, {unit['date']}>"
            base_id = f"{doc['id']}-add-{unit['number']}"
            locator, title = heading, f"부칙 ({unit['date']} 개정분 적용례·경과조치)"

        paras = unit["paras"]
        groups = pack_paragraphs(paras) if sum(len(p) for p in paras) > MAX_CHARS else [paras]
        for i, group in enumerate(groups, 1):
            split = len(groups) > 1
            text = f"{law} {heading}\n" + "\n".join(group)
            chunks.append(Chunk(
                id=f"{base_id}.{i}" if split else base_id,
                kind=unit["kind"],
                locator=locator + (clause_range(group) if split else ""),
                title=title,
                text=text,
                search_text=clean_for_search(text),
                **common,
            ))
    return chunks
