"""registry.yaml에 적힌 문서를 조각(JSONL)으로 만든다.

실행: python -m scripts.kb.build_chunks
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import yaml
from kiwipiepy import Kiwi

from app.core.rag.schema import Chunk, write_jsonl
from scripts.kb.parse_law import BODY_SIZE, body_lines, parse_law
from scripts.kb.pdf_text import SpacingModel

KB = Path("app/data/knowledge")


def load_manual(doc: dict) -> list[Chunk]:
    """손으로 옮긴 문서(manual/*.yaml)를 조각으로 읽는다."""
    data = yaml.safe_load((KB / "manual" / doc["file"]).read_text(encoding="utf-8"))
    common = dict(
        doc_id=doc["id"], tier=doc["tier"], source=doc["title"],
        effective_date=doc.get("effective_date"), date_label=doc.get("date_label", "시행"),
        url=doc.get("url"), note=doc.get("note"),
    )
    chunks = []
    for item in data["chunks"]:
        item = {**common, **item}
        item["text"] = item["text"].strip()
        chunks.append(Chunk(**item))
    return chunks


def load_glossary(doc: dict, built: dict[str, Chunk]) -> list[Chunk]:
    """용어 사전(app/data/reference/glossary.yaml)을 조각으로 만든다. 근거 조각의 출처 표기를 풀이 아래에 붙인다."""
    data = yaml.safe_load((KB.parent / "reference" / doc["file"]).read_text(encoding="utf-8"))
    chunks = []
    for term in data["terms"]:
        missing = [b for b in term["basis"] if b not in built]
        if missing:
            raise ValueError(f"용어 {term['key']}: 근거 조각이 없습니다 {missing}")
        lines = [f"용어 풀이 > {term['term']}", f"[쉬운 풀이] {term['plain']}"]
        if term.get("aka"):
            lines.append("[같은 말] " + ", ".join(term["aka"]))
        if term.get("defined") is False:
            lines.append("[주의] 받은 문서에 이 용어의 뜻풀이는 없어 일반적인 뜻으로 적었습니다.")
        lines.append("[근거] " + "; ".join(f"{built[b].source} {built[b].locator}".strip() for b in term["basis"]))
        chunks.append(Chunk(
            id=f"term-{term['key']}", doc_id=doc["id"], tier=doc["tier"], kind="용어", source=doc["title"],
            locator=term["term"], title=f"{term['term']} 뜻", text="\n".join(lines),
            aliases=[*term.get("aka", []), f"{term['term']}이 뭐예요"],
            effective_date=doc.get("effective_date"), date_label=doc.get("date_label", "시행"), note=doc.get("note"),
        ))
    return chunks


def main() -> int:
    registry = yaml.safe_load((KB / "registry.yaml").read_text(encoding="utf-8"))
    docs = [d for d in registry["documents"] if d.get("parser")]

    law_docs = [d for d in docs if d["parser"] == "law"]
    # 띄어쓰기 통계는 법령의 줄 안쪽 글로 배운다. 민법처럼 옛 문체("동의없이", "①사기나")인 법은
    # 공용 통계를 흐리므로(spacing_fit: false) 빼고, 그 법만 '공용 + 자기 글'로 배운 통계를 따로 쓴다.
    body_texts = {}
    for doc in law_docs:
        _, lines = body_lines(KB / "raw" / doc["file"])
        body_texts[doc["id"]] = [l.text for l in lines if l.size == BODY_SIZE]
    shared_ids = [d["id"] for d in law_docs if d.get("spacing_fit") is not False]
    kiwi = Kiwi()
    models = {None: SpacingModel(kiwi)}
    for doc_id in shared_ids:
        models[None].fit(body_texts[doc_id])
    for doc in law_docs:
        if doc["id"] not in shared_ids:
            models[doc["id"]] = SpacingModel(kiwi)
            for doc_id in [*shared_ids, doc["id"]]:
                models[doc["id"]].fit(body_texts[doc_id])

    overlay = yaml.safe_load((KB / "manual" / "aliases.yaml").read_text(encoding="utf-8")) or {}
    unused = set(overlay)

    all_ids: Counter[str] = Counter()
    built: dict[str, Chunk] = {}
    for doc in sorted(docs, key=lambda d: d["parser"] == "glossary"):   # 용어 사전은 다른 조각을 근거로 가리키므로 맨 뒤에 만든다
        if doc["parser"] == "glossary":
            chunks = load_glossary(doc, built)
        elif doc["parser"] == "law":
            chunks = parse_law(KB / "raw" / doc["file"], doc, models.get(doc["id"], models[None]))
        elif doc["parser"] == "manual":
            chunks = load_manual(doc)
        else:
            raise ValueError(f"{doc['id']}: 모르는 parser {doc['parser']!r}")
        if drop := set(doc.get("exclude_chunks", [])):   # 뽑은 조 안에서도 주제와 무관한 조각은 뺀다
            if missing := drop - {c.id for c in chunks}:
                raise ValueError(f"{doc['id']}: exclude_chunks에 있지만 만들어지지 않은 조각 {sorted(missing)}")
            chunks = [c for c in chunks if c.id not in drop]
        for chunk in chunks:
            if chunk.id in overlay:
                chunk.aliases = [*chunk.aliases, *overlay[chunk.id]]
                unused.discard(chunk.id)
        built.update({c.id: c for c in chunks})
        write_jsonl(KB / "chunks" / f"{doc['id']}.jsonl", chunks)
        all_ids.update(c.id for c in chunks)
        sizes = [len(c.text) for c in chunks]
        print(f"{doc['id']:<14} {len(chunks):>4}개  글자수 중앙 {sorted(sizes)[len(sizes)//2]:>5}  최대 {max(sizes):>5}")

    duplicated = [i for i, n in all_ids.items() if n > 1]
    if duplicated or unused:
        print("중복 id:", duplicated, "/ aliases.yaml에만 있는 id:", sorted(unused))
        return 1
    print(f"합계 {sum(all_ids.values())}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
