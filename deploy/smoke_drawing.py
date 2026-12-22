"""Bài thử một lượt kiểm bản vẽ trên hệ thống đang chạy. Chỉ dùng cho môi trường tạm của compose-smoke.sh."""

import json
import os
import time
from pathlib import Path

import httpx

SAMPLES = Path("samples/drawing")
base = os.environ.get("SMOKE_BASE_URL", "http://web/api")

with httpx.Client(base_url=base, timeout=30, trust_env=False) as http:

    def call(method: str, path: str, **kwargs) -> httpx.Response:
        return http.request(method, path, **kwargs).raise_for_status()

    token = call("POST", "/auth/login", json={"username": "smoke", "password": os.environ["SMOKE_PASSWORD"]}).json()
    http.headers["Authorization"] = f"Bearer {token['access_token']}"
    project = {
        "name": "Smoke",
        "crs": "EPSG:5897",
        "design_speed_kmh": 100,
        "road_class": "cao_toc",
        "terrain": "dong_bang",
    }
    root = f"/drawing/projects/{call('POST', '/drawing/projects', json=project).json()['id']}"
    call("POST", f"{root}/files", files={"file": ("tuyen_mau.xml", (SAMPLES / "tuyen_mau.xml").read_bytes())})
    job = call("POST", f"{root}/process").json()["job_id"]
    for _ in range(60):
        state = call("GET", f"/jobs/{job}").json()
        if state["status"] in ("succeeded", "failed"):
            break
        time.sleep(1)
    if state["status"] != "succeeded":
        raise SystemExit(f"Kiểm bản vẽ không chạy được: {state['status']} {state.get('error') or ''}")

    found = {v["rule_id"] for v in call("GET", f"{root}/violations").json()}
    expected = {v["rule_id"] for v in json.loads((SAMPLES / "expected_violations.json").read_text("utf-8"))}
    if missing := expected - found:
        raise SystemExit(f"Thiếu vi phạm đã gài: {sorted(missing)}")
    if call("GET", f"{root}/corridor.glb").content[:4] != b"glTF":
        raise SystemExit("Mô hình thân đường không phải GLB")
    print(f"PASS kiểm bản vẽ: {len(found)} luật bắt lỗi, có mô hình 3D")
