"""Local smoke against actual app API with lawful data, no network calls, no index promotion.

Run from repo with PYTHONPATH=backend and this script path. Supply data root as argument.
Always uses a new isolated dev DB and Fake providers; never touches current app.db.
"""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

if not __debug__:
    raise RuntimeError("Requires assertions")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("data_root", type=Path)
parser.add_argument(
    "--annex-reference-only", action="store_true", help="Keep 51-bgtvt-kem.pdf in page lookup only"
)
args = parser.parse_args()
data_root = args.data_root.resolve()
repo = Path.cwd().resolve()
old = (data_root.parent / "tcvn-logs/legal_corpus-s109-20261217").resolve()
site = (data_root.parent / "tcvn-logs/hn01-20261217").resolve()
boundaries = (data_root.parent / "tcvn-logs/s106").resolve()
output = data_root / ("local-run-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f"))
output.mkdir()
# Retain /drawing/references public per-page lookup, with only original extraction, not unreviewed OCR.
references = output / "legal-reference"
additional = data_root / "legal-additions"
metadata = json.loads((additional / "official-records-verified-v3.json").read_text())
by_url = {url: m for m in metadata for url in m["matched_pdf_urls"]}
assert len(by_url) == 15 and all(m["all_expected_matched"] for m in metadata)
roots = [old, additional]
for root in roots:
    for record in json.loads((root / "handoff.json").read_text()):
        source = (root / record["normalized_path"]).resolve()
        assert source.is_relative_to((root / "normalized").resolve())
        assert source.suffix == ".jsonl" and source.parent.name.startswith("vanban-")
        assert hashlib.sha256(source.read_bytes()).hexdigest() == record["normalized_sha256"]
        target = references / "normalized" / source.parent.name / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
os.environ.update(
    DATABASE_URL=f"sqlite:///{output / 'app.db'}",
    DATA_DIR=str(output / "app-data"),
    UPLOAD_DIR=str(output / "app-data/uploads"),
    JWT_SECRET=secrets.token_hex(32),
    ENV="dev",
    LLM_PROVIDER="fake",
    EMBEDDER="fake",
    DRAWING_SITE_MANIFEST=str(site / "site.json"),
    DRAWING_LIBRARY_DIR=str(references),
    DRAWING_DEM_PATH="",
    DRAWING_PROVINCE_BOUNDARIES="",
    DRAWING_PROVINCE_TABLE="",
)
# Pydantic optional Path empty env would otherwise become '.', so explicitly remove unset config.
for k in ["DRAWING_DEM_PATH", "DRAWING_PROVINCE_BOUNDARIES", "DRAWING_PROVINCE_TABLE"]:
    os.environ.pop(k)
# No repo .env (avoid accidental inherited providers); cwd check.
assert not (repo / ".env").exists(), "Refuse to load a local .env in smoke run"
from app.api.main import app
from app.auth.admin import UserCreate, insert_user
from app.core.db import SessionLocal, engine, init_db
from app.drawing.geo.provinces import ProvinceChecker
from app.jobs.worker import run_once
from app.site import LocalSiteProvider
from fastapi.testclient import TestClient


def verify(root):
    subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=root, check=True, stdout=subprocess.DEVNULL)


verify(old)
verify(site)
verify(boundaries)
p = LocalSiteProvider(site / "site.json")
summary = {
    "repo_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    "date": datetime.now(UTC).isoformat(),
    "data_mode": "local demonstration; no legal or professional review",
    "site": {
        "id": p.manifest.package_id,
        "bbox": p.manifest.bbox,
        "layers": {x: len(p.read_osm(x) or []) for x in ["roads", "buildings", "rail", "waterways"]},
        "dem_status": "DSM checksum checked, sample DEM warnings possible, no engineering use",
    },
}
checker = ProvinceChecker.load(boundaries / "normalized/vnm-adm1.geojson", boundaries / "S1-06-vn2000.csv")
summary["province_reference"] = {
    "features": len(checker.provinces),
    "hanoi": checker.province_at(105.82, 21.0).name,
    "hcm": checker.province_at(106.7, 10.8).name,
    "enabled": False,
    "reason": "preliminary geographic/reference check only; not authoritative design CRS",
}

init_db(engine)
password = secrets.token_urlsafe(24)
with SessionLocal() as db:
    insert_user(
        db, UserCreate(username="local_data_smoke", password=password, role="admin").new_user(), actor_id=None
    )
    db.commit()


def drain():
    n = 0
    while True:
        with SessionLocal() as db:
            if not run_once(db, "local-data-smoke"):
                break
        n += 1
        if n > 1000:
            raise RuntimeError("too many jobs")
    return n


numbers = {
    "146-vbhn-vpqh.signed.pdf": ("146/2026/VBHN-LQ-VPQH", "VBHN"),
    "luat135-2025.pdf": ("135/2025/QH15", "LUAT"),
    "35-2024-qh15.pdf": ("35/2024/QH15", "LUAT"),
    "49-vbhn-vpqh.pdf": ("49/VBHN-VPQH", "VBHN"),
    "57-bgtvt.pdf": ("57/2024/TT-BGTVT", "THONG_TU"),
    "15-bxd.pdf": ("15/2023/TT-BXD", "THONG_TU"),
}


def check(resp, expected=200):
    if resp.status_code != expected:
        raise RuntimeError(f"{resp.request.method} {resp.request.url.path}: {resp.status_code}")
    return resp.json()


with TestClient(app) as client:
    auth = check(client.post("/auth/login", json={"username": "local_data_smoke", "password": password}))
    headers = {"Authorization": "Bearer " + auth["access_token"]}

    def get(path, **kwargs):
        return check(client.get(path, headers=headers, **kwargs))

    def post(path, expected=200, **kwargs):
        return check(client.post(path, headers=headers, **kwargs), expected)

    hits = get("/drawing/references", params={"q": "QCVN 41:2024/BGTVT"})
    proof = [
        {"source": r["source"], "page": r["page"]} for r in hits if r["source"].endswith("/51-bgtvt-kem.pdf")
    ]
    assert proof
    summary["annex_lookup"] = proof[:2]
    jobs = []
    summary["reference_only"] = []
    for root in roots:
        for r in json.loads((root / "handoff.json").read_text()):
            raw = root / r["raw_path"]
            normalized = root / r["normalized_path"]
            assert raw.resolve().is_relative_to(root.resolve()) and normalized.resolve().is_relative_to(
                root.resolve()
            )
            with raw.open("rb") as f:
                assert hashlib.file_digest(f, "sha256").hexdigest() == r["raw_sha256"]
            with normalized.open("rb") as f:
                assert hashlib.file_digest(f, "sha256").hexdigest() == r["normalized_sha256"]
            doc_number, doc_type = numbers.get(
                Path(r["source"]).name, (r.get("doc_number"), r.get("doc_type"))
            )
            data = {
                "source": r["source"] + " | " + r.get("official_record", ""),
                "license": r["license"],
                "confidential": "false",
            }
            if root == additional:
                m = by_url[r["source"]]
                assert r["official_record"] == m["official_record"]
                doc_number = m["fields"]["Số ký hiệu"]
                if Path(r["source"]).name in ("51-bgtvt-kem.pdf", "pl217.pdf"):
                    data["source"] += " | Tệp đính kèm / phụ lục"
            if doc_number:
                data["doc_number"] = doc_number
            if doc_type:
                data["doc_type"] = doc_type
            if args.annex_reference_only and Path(r["source"]).name == "51-bgtvt-kem.pdf":
                summary["reference_only"].append(r["source"])
                print("reference only", r["source"], flush=True)
                continue
            with raw.open("rb") as f:
                up = post(
                    "/corpus/upload",
                    202,
                    files={"file": (Path(r["source"]).name, f, "application/pdf")},
                    data=data,
                )
            jobs.append(up["job_id"])
            print("queued", Path(r["source"]).name, flush=True)
    drain()
    statuses = [get("/jobs/" + str(j)) for j in jobs]
    documents = get("/documents")
    summary["legal"] = {
        "queued": len(jobs),
        "succeeded": sum(j["status"] == "succeeded" for j in statuses),
        "failed": [j["id"] for j in statuses if j["status"] != "succeeded"],
        "document_count": len(documents),
        "pages": sum(d["page_count"] for d in documents),
        "document_level_needs_ocr": sum(d["needs_ocr"] for d in documents),
    }
    summary["legal"]["documents"] = [
        {**d, "chunks": len(get(f"/documents/{d['id']}/chunks"))} for d in documents
    ]
    print("legal result", summary["legal"]["succeeded"], summary["legal"]["document_count"], flush=True)
    refs = get("/drawing/references", params={"q": "đường bộ"})
    summary["reference_search"] = {
        "query": "đường bộ",
        "matches": len(refs),
        "examples": [{k: r.get(k) for k in ["source", "page"]} for r in refs[:2]],
    }
    assert refs, "Public page reference index must return a hit"
    assert summary["legal"]["succeeded"] == len(documents) == 21 - len(summary["reference_only"])
    (output / "ingest.json").write_text(json.dumps(summary, ensure_ascii=False, default=str))
    idx = post("/index/reindex", 202)
    drain()
    summary["index"] = {
        "job": get("/jobs/" + str(idx["job_id"]))["status"],
        "versions": get("/index/versions"),
        "promoted": False,
        "embedder": "fake-hash-256 (dev only)",
    }
    assert summary["index"]["job"] == "succeeded"
    assert summary["index"]["versions"] and all(v["status"] == "ready" for v in summary["index"]["versions"])
    # Route is deliberately synthetic, no engineering height is inferred.
    project = {
        "name": "Kiểm thử Ngã Tư Sở – dữ liệu minh họa",
        "crs": "EPSG:32648",
        "design_speed_kmh": 100,
        "road_class": "cao_toc",
        "terrain": "dong_bang",
    }
    key = post("/drawing/projects", 201, json=project)["id"]
    post(
        f"/drawing/projects/{key}/sketch",
        json={
            "points": [[105.8200, 21.0050], [105.8255, 21.0050]],
            "source": "map",
            "lane_width": 3.75,
            "lanes": 2,
            "z_start": 7,
            "z_end": 8,
            "confirmed": True,
        },
    )
    job = post(f"/drawing/projects/{key}/process", params={"mode": "demo"})
    assert get("/jobs/" + str(job["job_id"]))["status"] == "succeeded"
    vs = get(f"/drawing/projects/{key}/violations", params={"include_info": True})
    model = get(f"/drawing/projects/{key}/model")
    summary["drawing"] = {
        "project_id": key,
        "g_cross_count": sum(v.get("rule_id") == "G-CROSS" for v in vs),
        "g_cross": [
            {"rule_id": v["rule_id"], "explanation": v.get("explanation"), "sta_from": v.get("sta_from")}
            for v in vs
            if v.get("rule_id") == "G-CROSS"
        ],
        "data_source": "hn01, illustrative OSM; synthetic route, no clearance/inspection conclusion",
        "warnings": model.get("model", {}).get("source", {}).get("warnings", []),
    }
    assert summary["drawing"]["g_cross_count"] > 0
    (output / "run-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    print(
        json.dumps(
            {k: v for k, v in summary.items() if k not in ["legal", "index"]}, ensure_ascii=False, default=str
        ),
        flush=True,
    )
    print("index built", summary["index"]["job"], "not promoted", flush=True)
