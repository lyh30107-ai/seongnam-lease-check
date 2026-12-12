"""Build the Seongnam road-to-parcel index from the public REB complex CSV."""
import argparse
import csv
import re
from pathlib import Path

DISTRICTS = {"41131": "수정구", "41133": "중원구", "41135": "분당구"}
ROAD = re.compile(r"[가-힣A-Za-z0-9·ㆍ.]+(?:로|길) [1-9][0-9]*(?:-[1-9][0-9]*)?")
LOT = re.compile(r"경기도 성남(수정구|중원구|분당구) ([가-힣0-9]+동) (산\s*)?([0-9]+)(?:-([0-9]+))?")
OUTPUT = Path(__file__).resolve().parents[1] / "app/data/addresses/seongnam.tsv"


def build_index(source, output):
    entries = set()
    uncertain_roads = set()
    with source.open(encoding="cp949", newline="") as stream:
        for row in csv.DictReader(stream):
            pnu = row["필지고유번호"].strip()
            district = DISTRICTS.get(pnu[:5])
            street = " ".join(row["도로명주소"].split())
            if not district or not ROAD.fullmatch(street):
                continue
            city = f"경기도 성남시 {district}"
            road = f"{city} {street}"
            lot = LOT.fullmatch(" ".join(row["주소"].split()))
            if not re.fullmatch(r"[0-9]{19}", pnu) or not lot or district != lot[1]:
                uncertain_roads.add(road)
                continue
            mountain = bool(lot[3])
            main, sub = int(lot[4]), int(lot[5] or 0)
            suffix = f"{2 if mountain else 1}{main:04d}{sub:04d}"
            if not main or pnu[10:] != suffix:
                uncertain_roads.add(road)
                continue
            lot_number = f"{'산' if mountain else ''}{main}" + (f"-{sub}" if sub else "")
            entries.add((road, f"{city} {lot[2]} {lot_number}", pnu))
    records = sorted(row for row in entries if row[0] not in uncertain_roads)
    if not records:
        raise ValueError("성남시 주소 형식과 PNU가 일치하는 행이 없습니다.")
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("road", "lot", "pnu"))
        writer.writerows(records)
    print(f"{len(records):,}개 주소·필지 조합을 기록했습니다.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="한국부동산원 공식 공동주택 단지 식별정보 기본정보 CSV")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    build_index(args.source, args.output)
