"""Evidence from the property heading, rank/purpose columns and current-rights summary."""
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.core.lookups import LookupError, ocr_word_lines


UNIT = re.compile(r"제?(\d+)동(?:제?\d+[층충])?제?(\d+)호")
TITLE = re.compile(r"등기사항(?:전부|일부)증명서")
RANK = re.compile(r"\d+(?:-\d+)?")
KINDS = ("근저당권", "저당권", "가압류", "압류", "가처분", "전세권", "신탁", "임차권")
CANCEL = re.compile(r"^(\d+(?:-\d+)?)번(" + "|".join(KINDS) + r")(?:설정)?(?:등기)?말소$")
MONEY = re.compile(r"채권최고액(?:금)?([\d,]+)원")


@dataclass
class Row:
    page: int
    line: int
    words: list

    @property
    def text(self):
        return "".join(w["텍스트"].replace(" ", "") for w in self.words)

    @property
    def box(self):
        return [min(w["왼쪽"] for w in self.words), min(w["위"] for w in self.words),
                max(w["오른쪽"] for w in self.words), max(w["아래"] for w in self.words)]


def _section(text):
    if "소유권이외의권리에관한사항" in text or ("저당권" in text and "전세권" in text and text.startswith("3.")):
        return "을구"
    if "소유권에관한사항" in text:
        return "갑구"
    if "표제부" in text or "참고사항" in text:
        return ""
    return None


def _table_rows(lines, header):
    # Infer the rank and purpose columns from their headings. Parties and their
    # addresses live in the columns to the right and must not become purposes.
    def column_right(label):
        for start in range(len(header.words)):
            text = ""
            for word in header.words[start:]:
                text += word["텍스트"].replace(" ", "")
                if text == label:
                    return word["오른쪽"]
                if not label.startswith(text):
                    break
        return None

    boundary = column_right("순위번호")
    purpose_right = column_right("등기목적") or column_right("목적")
    if boundary is None or purpose_right is None or boundary >= purpose_right:
        return
    other_cols = [w["왼쪽"] for w in header.words if w["왼쪽"] > purpose_right]
    if not other_cols:
        return
    right = min(other_cols)
    ranks = []
    for line in lines:
        for w in line.words:
            if w["왼쪽"] < boundary and RANK.fullmatch(w["텍스트"]):
                ranks.append(w)
    for index, rank in enumerate(ranks):
        lo = rank["위"] - (rank["아래"] - rank["위"]) * .95
        if index + 1 < len(ranks):
            following = ranks[index + 1]
            hi = following["위"] - (following["아래"] - following["위"]) * .95
        else:
            hi = 1
        for line in lines:
            aligned = [w for w in line.words if lo <= w["위"] < hi]
            purpose = [w for w in aligned if boundary <= w["왼쪽"] < right and w["오른쪽"] <= right + .025]
            if purpose:
                cell = Row(line.page, line.line, purpose)
                yield rank["텍스트"], cell, Row(line.page, line.line, [rank, *purpose]), None
            details = [w for w in aligned if w["왼쪽"] >= right]
            if details:
                for i, word in enumerate(details):
                    if "채권최고액" in word["텍스트"].replace(" ", ""):
                        for end in range(i+1, min(i+5, len(details))+1):
                            cell = Row(line.page, line.line, details[i:end])
                            amount = MONEY.fullmatch(cell.text)
                            if amount:
                                yield rank["텍스트"], cell, cell, int(amount[1].replace(",", ""))
                                break


def _near(raw, expected):
    # A noisy label is eligible only with a separate, explicit reference to the
    # same section/rank. Never use a similar-looking label to select a rank.
    if len(raw) != len(expected) or not raw or not any(x == y for x, y in zip(raw, expected)):
        return False
    a, b = (unicodedata.normalize("NFD", s) for s in (raw, expected))
    differences = sum(max(end-start, stop-begin) for op, start, end, begin, stop
                      in SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op != "equal")
    return differences <= 2


def _label_matches(raw, kind):
    value = raw.removesuffix("설정")
    if value in KINDS:
        return value == kind
    return _near(value, kind)


def extract_registry(tokens, filename, digest, source, heading_reads=None, native_title=False):
    pages = defaultdict(list)
    for page, words in ocr_word_lines(tokens):
        pages[page].append(Row(page, len(pages[page])+1, words))
    if not native_title and not any(TITLE.search(row.text) for rows in pages.values() for row in rows):
        raise LookupError("등기사항증명서의 표제를 확인할 수 없습니다.")
    evidence, facts, warnings = {}, [], []

    def cite(row, field, value):
        key = f"{digest}:p{row.page}:l{row.line}:{field}"
        original = " ".join(w["텍스트"] for w in row.words)
        evidence[key] = dict(evidence_id=key, doc_version_hash=digest, field=field, value=value, raw_text=original,
                             page=row.page, line=row.line, bbox=row.box, bbox_unit="정규화", status="read")
        return key

    def fact(label, ids):
        facts.append({"label": label, "evidence_ids": ids})

    candidates = {}
    for page, lines in pages.items():
        choices = {}
        for row in lines:
            if row.box[1] > .35:
                continue
            alternate = (heading_reads or {}).get((page, row.line))
            reads = [row]
            if alternate:
                reads.append(Row(page, row.line, [{**row.words[0], "텍스트": alternate,
                    "왼쪽": row.box[0], "위": row.box[1], "오른쪽": row.box[2], "아래": row.box[3]}]))
            for read in reads:
                for m in UNIT.finditer(read.text):
                    prefix = read.text[:m.start()]
                    if "집합건물" in prefix:
                        address = prefix.partition("집합건물")[2].lstrip("]】) ")
                        if address:
                            choices.setdefault((address, m[1], m[2]), read)
        if len({key[1:] for key in choices}) > 1:
            raise LookupError("같은 쪽의 동·호 판독이 서로 다릅니다. 원문을 확인해 주세요.")
        candidates[page] = choices
    common = set.intersection(*(set(choices) for choices in candidates.values()))
    if len(common) != 1:
        raise LookupError("모든 쪽에서 일치하는 동·호와 소재지를 확인할 수 없습니다. 표제 행을 확인해 주세요.")
    subject = common.pop()
    _, dong, ho = subject
    unit = f"{dong}동 {ho}호"
    fact(unit, [cite(choices[subject], "registry.unit", unit) for choices in candidates.values()])
    body, summary, amounts = defaultdict(list), defaultdict(list), defaultdict(list)
    empty, tables = defaultdict(list), set()
    for page, lines in pages.items():
        is_summary = any("주요등기사항요약" in r.text for r in lines)
        section, header, group = "", None, []

        def flush():
            if header and section:
                for rank, cell, original, amount in _table_rows(group, header):
                    key = (section, rank)
                    if amount is not None and not is_summary:
                        amounts[key].append((amount, original))
                    elif amount is None:
                        (summary if is_summary else body)[key].append((cell.text, original))

        for row in lines:
            new = _section(row.text)
            is_header = "순위번호" in row.text and "목적" in row.text
            if new is not None or is_header:
                flush()
                if new is not None:
                    section = new
                header, group = (row if is_header else None), []
                if is_header and section and not is_summary:
                    tables.add(section)
            elif section:
                group.append(row)
                if row.text.strip("-·•.()") == "기록사항없음":
                    empty[section, is_summary].append(row)
        flush()

    cancelled, disputed = set(), set()
    for (section, rank), cells in body.items():
        for raw, action_row in cells:
            link = CANCEL.fullmatch(raw.replace("둥기", "등기"))
            if not link:
                continue
            target, kind = link.groups()
            key = (section, target)
            targets = [(s, row) for s, row in body.get(key, []) if _label_matches(s, kind)]
            if len(targets) != 1 or int(target.split("-")[0]) >= int(rank.split("-")[0]) or any(
                _label_matches(s, kind) for s, _ in summary.get(key, [])
            ):
                warnings.append(f"{section} {rank}번의 말소 대상 {target}번을 원문에서 확인하세요.")
                disputed.add((key, kind))
                continue
            description = f"{section} {rank}번 → {target}번 {kind} 말소"
            ids = [cite(action_row, f"registry.{section}.{rank}.cancel.{target}", raw),
                   cite(targets[0][1], f"registry.{section}.{target}.{kind}", targets[0][0])]
            fact(description, ids)
            cancelled.add((key, kind))

    for key, cells in body.items():
        section, rank = key
        for raw, row in cells:
            kind = raw.removesuffix("설정")
            if kind not in KINDS or (key, kind) in cancelled:
                continue
            matches = [(s, r) for s, r in summary.get(key, []) if _label_matches(s, kind)]
            ids = [cite(row, f"registry.{section}.{rank}.{kind}", raw)]
            status = "존속 여부 확인 필요"
            if len(matches) == 1 and (key, kind) not in disputed:
                status = "발급본에 존속"
                ids.append(cite(matches[0][1], f"registry.summary.{section}.{rank}.{kind}", matches[0][0]))
            label = f"{section} {rank}번 {kind} · {status}"
            if kind == "근저당권" and len(amounts[key]) == 1:
                amount, amount_row = amounts[key][0]
                ids.append(cite(amount_row, f"registry.{section}.{rank}.maximum", amount))
                label += f" · 채권최고액 {amount:,}원"
            fact(label, ids)
    if empty["을구", False] and "을구" not in tables and not any(k[0] == "을구" for k in summary):
        r = empty["을구", False][0]
        fact("을구 기록사항 없음 · 채권최고액 기재 없음", [cite(r, "registry.을구.empty", "기록사항 없음")])
    elif not any(k[0] == "을구" for k in body):
        warnings.append("을구의 등기 내역을 확정하지 못했습니다.")
    if any("가처분" in r.text or "압류" in r.text or "등기말소" in r.text
           for lines in pages.values() for r in lines) and not any(
               key.startswith("registry.갑구.") or key.startswith("registry.을구.") and key != "registry.을구.empty"
               for key in (item["field"] for item in evidence.values())):
        warnings.append("권리 관련 문구가 있지만 순위번호와 연결하지 못했습니다. 말소·존속 여부는 원문 확인이 필요합니다.")
    if len(facts) == 1:
        warnings.append("권리 행을 확인할 수 없습니다. 원문을 검토해 주세요.")
    return {"kind":"registry", "filename":filename, "source":source, "saved_response":source.startswith("저장된 OCR"),
            "doc_version_hash":digest, "unit":unit, "registry_facts":facts,
            "evidence":list(evidence.values()), "warnings":warnings}
