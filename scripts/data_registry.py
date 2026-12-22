"""Build a local review registry. Never train, promote or write to the app."""

import argparse
import json
from pathlib import Path

from data_verify import check, read, require

LEGAL = "legal_current_review"
TECH = "technical_learning"
PROCESS = "process_and_schedule"
EVIDENCE = "evidence/benchmarks"


def build(base, extras):
    groups = {key: [] for key in (LEGAL, TECH, PROCESS, EVIDENCE)}

    def add(group, folder, row, fields=None):
        name = row.get("raw_path") or row["path"]
        path = check(folder, name, row["sha256"])
        item = {k: row[k] for k in ("source", "sha256")}
        item["license"] = row.get("license") or row.get("rights")
        item["received_at"] = row.get("received_at") or row.get("retrieved_at")
        require(all(item.values()), path)
        item["path"] = str(path.relative_to(base))
        item["manifest"] = (
            str((folder / "manifest.json").relative_to(base)) if folder != base else "catalog.json"
        )
        item["state"] = "privacy_hold" if group == PROCESS else "needs_review"
        if str(row.get("attachment_kind", "")).startswith("future"):
            item["state"] = "future_hold"
        if str(row.get("attachment_kind", "")).startswith("historical"):
            item["state"] = "historical_hold"
        if group == LEGAL:
            fields = fields or {}
            item.update(
                official_record=row.get("official_record"),
                doc_number=fields.get("Số ký hiệu", row.get("doc_number")),
                effective_date_as_published=fields.get("Ngày có hiệu lực"),
                legal_effect=None,
                attachment_kind=row.get("attachment_kind"),
            )
        groups[group].append(item)

    records = read(base / "tcvn-data-20261222/legal-additions/official-records-verified-v3.json")
    verified = {url: m["fields"] for m in records for url in m["matched_pdf_urls"]}
    for row in read(base / "catalog.json")["sources"]:
        group = (
            LEGAL
            if row["path"].startswith(("tcvn-logs/legal_corpus-", "tcvn-data-20261222/legal-additions/"))
            else EVIDENCE
        )
        add(group, base, row, verified.get(row["source"]))
    for group, folder in extras:
        folder = (base / folder).resolve()
        require(folder.is_relative_to(base), folder)
        manifest = read(folder / "manifest.json")
        if group == LEGAL:
            records = read(folder / "official-records.json")
            official = {r["official_record"]: r for r in records.values()}
            for row in manifest:
                require(not row.get("error"), row["source"])
                record = official[row["official_record"]]
                require(
                    row["source"] in record["links"]
                    and row["source"].startswith("https://datafiles.chinhphu.vn/")
                    and row["official_record"].startswith("https://vanban.chinhphu.vn/"),
                    row["source"],
                )
                add(group, folder, row, record["fields"])
        else:
            for row in manifest.get("files", [manifest]):
                add(group, folder, row)
    return {"purpose": "review only", "collections": groups}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--add", action="append", nargs=2, default=[], metavar=("GROUP", "FOLDER"))
    args = parser.parse_args()
    print(json.dumps(build(args.base.resolve(), args.add), ensure_ascii=False, indent=2))
