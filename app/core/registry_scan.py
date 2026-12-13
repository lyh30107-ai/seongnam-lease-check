"""Read an uploaded registry locally and retain only cited original image regions."""
import base64
import csv
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.agent.attachments import _filename
from app.core.lookups import LookupError, read_saved_tokens, ocr_word_lines
from app.core.registry_rows import extract_registry, Row, TITLE

def _run(command, timeout):
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=timeout).stdout


def _tesseract_pages(directory, count):
    _run(["pdftoppm", "-scale-to", "1800", "-png", str(directory / "source.pdf"),
          str(directory / "scan")], 60)
    pages = []
    native_title = False
    for number, image in enumerate(sorted(directory.glob("scan-*.png"), key=lambda p: int(p.stem.split("-")[-1])), 1):
        path = directory / f"page-{number}.png"
        image.rename(path)
        with Image.open(path) as im:
            width, height = im.size
        output = _run(["tesseract", str(path), "stdout", "-l", "kor+eng", "--psm", "6", "tsv"], 35)
        tokens = []
        native_lines = defaultdict(list)
        for item in csv.DictReader(io.StringIO(output.decode()), delimiter="\t", quoting=csv.QUOTE_NONE):
            if item["level"] != "5" or not item["text"].strip():
                continue
            x, y, w, h = (int(item[k]) for k in ("left", "top", "width", "height"))
            if y / height < .35:
                key = (item["block_num"], item["par_num"], item["line_num"])
                native_lines[key].append(item["text"].strip())
            tokens.append({"text": item["text"], "confidence": max(0, float(item["conf"])) / 100,
                           "bbox_norm": [x/width, y/height, (x+w)/width, (y+h)/height]})
        native_title |= any(TITLE.search("".join(line)) for line in native_lines.values())
        pages.append({"page": number, "tokens": tokens})
    if len(pages) != count:
        raise LookupError("모든 쪽을 렌더링하지 못했습니다.")
    return json.dumps({"pages": pages}).encode(), native_title


def _read_heading_lines(directory, rows):
    reads, line_counts = {}, {}
    for page, words in ocr_word_lines(rows):
        line_counts[page] = line_counts.get(page, 0) + 1
        row = Row(page, line_counts[page], words)
        if row.box[1] > .35 or "합건물" not in row.text or not any(c.isdigit() for c in row.text):
            continue
        with Image.open(directory / f"page-{page}.png") as im:
            w, h = im.size
            x1, y1, x2, y2 = row.box
            path = directory / "heading.png"
            im.crop((max(0, int(x1*w)-4), max(0, int(y1*h)-3),
                     min(w, int(x2*w)+4), min(h, int(y2*h)+3))).save(path)
        reads[page, row.line] = _run(["tesseract", str(path), "stdout", "-l", "kor", "--psm", "7"], 10).decode().strip()
    return reads


def read_registry_pdf(data, filename):
    name = _filename(data, filename)
    digest = hashlib.sha256(data).hexdigest()
    try:
        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 10:
            raise LookupError("암호를 해제한 1~10쪽 등기부 PDF를 올려 주세요.")
        count = len(pdf.pages)
    except (PdfReadError, ValueError, OSError) as exc:
        if isinstance(exc, LookupError):
            raise
        raise LookupError("PDF를 열 수 없습니다.") from None
    with tempfile.TemporaryDirectory(prefix="lease-registry-") as tmp:
        directory = Path(tmp)
        (directory / "source.pdf").write_bytes(data)
        native_title = False
        try:
            if sys.platform == "darwin" and shutil.which("swift"):
                _run(["swift", str(Path(__file__).with_name("registry_vision.swift")), tmp], 150)
                raw = (directory / "ocr.json").read_bytes()
                engine = "Apple Vision"
            elif shutil.which("tesseract") and shutil.which("pdftoppm"):
                if b"kor" not in _run(["tesseract", "--list-langs"], 10).splitlines():
                    raise LookupError("로컬 OCR에 한국어 언어팩(tesseract-ocr-kor)이 필요합니다.")
                raw, native_title = _tesseract_pages(directory, count)
                engine = "Tesseract"
            else:
                raise LookupError("로컬 판독에는 macOS의 Swift 또는 한국어 Tesseract와 Poppler가 필요합니다.")
            rows = read_saved_tokens(raw)
            if {row["쪽"] for row in rows} != set(range(1, count+1)):
                raise LookupError("글자를 읽지 못한 쪽이 있습니다. 모든 쪽의 원문을 확인해 주세요.")
            headings = _read_heading_lines(directory, rows) if engine == "Tesseract" else None
        except (subprocess.SubprocessError, OSError) as exc:
            raise LookupError("로컬 OCR을 완료하지 못했습니다. 실행 환경과 PDF를 확인해 주세요.") from exc
        doc = extract_registry(rows, name, digest, f"로컬 OCR · {engine}", headings, native_title)
        for item in doc["evidence"]:
            with Image.open(directory / f"page-{item['page']}.png") as im:
                w, h = im.size
                x1, y1, x2, y2 = item["bbox"]
                crop = im.crop((max(0, int(w*x1)-3), max(0, int(h*y1)-2),
                                min(w, int(w*x2)+4), min(h, int(h*y2)+3)))
                crop.thumbnail((1100, 140))
                output = io.BytesIO()
                crop.convert("RGB").save(output, "PNG")
                item["image_png"] = base64.b64encode(output.getvalue()).decode()
        return doc
