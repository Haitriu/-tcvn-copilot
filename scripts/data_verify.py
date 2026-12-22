"""Offline audit of the December 2026 package. No application or network access."""

import csv
import hashlib
import json
from pathlib import Path


def require(condition, label):
    if not condition:
        raise ValueError(str(label))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(root, name, sha):
    path = (root / name).resolve()
    require(path.is_relative_to(root.resolve()) and digest(path) == sha, name)
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def validate_ocr(record, page, item):
    require(
        item["source"] == record["source"]
        and item["raw_sha256"] == record["raw_sha256"]
        and item["original_normalized_sha256"] == record["normalized_sha256"]
        and item["page"] == page,
        page,
    )
    expected = "needs_review" if item["text"].strip() else "empty_or_unreadable"
    score = item["mean_word_confidence"]
    require(item["status"] == expected and (0 <= score <= 100 if item["word_count"] else score is None), page)


def audit(base, with_ocr):
    logs = base / "tcvn-logs"
    data = base / "tcvn-data-20261222"
    old = logs / "legal_corpus-s109-20261217"
    new = data / "legal-additions"
    site = logs / "hn01-20261217"
    provinces = logs / "s106"
    design = base / "tcvn-data-design"
    traffic = base / "tcvn-data-traffic"
    for root in (old, new, site, provinces):
        for line in (root / "SHA256SUMS").read_text().splitlines():
            sha, name = line.split(maxsplit=1)
            check(root, name, sha)
    sources = []

    def add(root, name, sha, record):
        check(root, name, sha)
        fields = {k: record[k] for k in ("source", "license", "received_at")}
        require(all(fields.values()), name)
        sources.append(dict(fields, path=str((root / name).relative_to(base)), sha256=sha))

    for row in csv.DictReader((provinces / "sources.tsv").read_text().splitlines(), delimiter="\t"):
        add(provinces, row["path"], row["sha256"], row)
    for line in (site / "sources.tsv").read_text().splitlines():
        name, url, date = line.split("\t")
        path = "raw/hn01/" + name
        add(
            site,
            path,
            digest(site / path),
            {
                "source": url,
                "received_at": date,
                "license": "ODbL 1.0" if name.endswith(".xml") else "Copernicus WorldDEM-30, see LICENSES.md",
            },
        )
    for folder, key in ((design, "files"), (traffic, "raw")):
        for row in read(folder / "manifest.json")[key]:
            add(folder, row["path"], row["sha256"], row)
    national = data / "vietnam-osm-261221"
    manifest = read(national / "manifest.json")
    require(
        manifest["sha256"] == "b7647a98439bd9a76865d2edaa31385858abfd510b54a167b7bdbeb3c8cfffe3", "national"
    )
    add(national, "vietnam-261221.osm.pbf", manifest["sha256"], manifest)
    samples = read(design / "normalized/validation.json")
    for sample in samples:
        check(design, sample["source"], sample["source_sha256"])
        check(design, sample["normalized"], sample["sha256"])
    require(len(samples) == 9 and sum(x.get("elements", 0) for x in samples) == 148, "design")
    with (traffic / "observed_toronto.csv").open(encoding="utf8", newline="") as file:
        rows = list(csv.DictReader(file))
    require(len(rows) == 6048 and len({r["interval_start_local"] for r in rows}) == 168, "traffic")
    metadata = read(new / "official-records-verified-v3.json")
    by_url = {url: m for m in metadata for url in m["matched_pdf_urls"]}
    require(len(metadata) == 13 and len(by_url) == 15, "records")
    reports = []
    for root, batch, count in ((old, "s109", 6), (new, "additions", 15)):
        records = read(root / "handoff.json")
        require(len({r["raw_sha256"] for r in records}) == len(records) == count, batch)
        ocr = data / f"ocr-{batch}-vie-review"
        expected = set()
        empty = 0
        pages = 0
        for r in records:
            sha = r["raw_sha256"]
            add(root, r["raw_path"], sha, r)
            if root == new:
                m = by_url[r["source"]]
                require(m["official_record"] == r["official_record"] and m["all_expected_matched"], sha)
                sources[-1].update(official_record=m["official_record"], doc_number=m["fields"]["Số ký hiệu"])
            path = check(root, r["normalized_path"], r["normalized_sha256"])
            lines = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
            require(
                len(lines) == int(r["records"])
                and all(
                    x["page"] == i and x["source"] == r["source"] and x["raw_path"] == r["raw_path"]
                    for i, x in enumerate(lines, 1)
                ),
                path,
            )
            pages += len(lines)
            require([x["page"] for x in lines if x["status"] == "needs_ocr"] == r["needs_ocr_pages"], path)
            for page in r["needs_ocr_pages"]:
                file = ocr / f"{sha}-p{page:04d}.json"
                expected.add(file)
                if with_ocr:
                    item = read(file)
                    validate_ocr(r, page, item)
                    empty += int(not item["text"].strip())
        if with_ocr:
            require(not read(ocr / "errors.json") and expected == set(ocr.glob("*-p*.json")), ocr)
        reports.append(
            {"batch": batch, "pages": pages, "flagged": len(expected), "empty": empty if with_ocr else None}
        )
    require([(r["pages"], r["flagged"]) for r in reports] == [(404, 258), (1618, 481)], "pages")
    return {
        "legal": reports,
        "ocr_checked": with_ocr,
        "sources": sources,
        "traffic_rows": len(rows),
        "design_samples": len(samples),
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--skip-ocr", action="store_true")
    args = parser.parse_args()
    print(json.dumps(audit(args.base.resolve(), not args.skip_ocr), ensure_ascii=False, indent=2))
