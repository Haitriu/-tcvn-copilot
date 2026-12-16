import json
from io import BytesIO

import pytest
import shapely
import trimesh
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.samples import DEFAULT_DIR, build_model
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user


@pytest.mark.parametrize("missing_dem", [False, True])
def test_process_geo(settings: Settings, db: Session, missing_dem: bool) -> None:
    make_user(db, "survey", "contributor")
    if missing_dem:
        settings.drawing_dem_path = settings.data_dir / "missing.tif"
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "survey"))
        root = "/drawing/projects"
        key = client.post(root, json=build_model().project.model_dump()).json()["id"]
        url = f"{root}/{key}"
        xml = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
        assert client.post(url + "/files", files={"file": ("tuyen_mau.xml", xml)}).status_code == 200
        assert client.get(url + "/corridor.glb").status_code == 409
        assert client.post(url + "/layers", files={"file": ("bad.geojson", b"{}")}).status_code == 422
        boundary = shapely.to_geojson(shapely.box(105.9, 20.59, 105.92, 20.61))
        assert client.post(url + "/layers", files={"file": ("row.geojson", boundary)}).status_code == 200
        job = client.post(url + "/process").json()
        assert client.get(f"/jobs/{job['job_id']}").json()["status"] == "succeeded"

        body = client.get(url + "/model").json()
        assert body["centerline"]["type"] == "LineString"
        assert body["centerline"]["coordinates"][0] == pytest.approx([105.905, 20.60], abs=1e-6)
        assert body["km_posts"][1]["label"] == "Km 0+100"
        assert body["km_posts"][1]["coordinates"] == body["centerline"]["coordinates"][20]
        glb = client.get(url + "/corridor.glb")
        assert glb.status_code == 200 and glb.headers["content-type"] == "model/gltf-binary"
        scene = trimesh.load(BytesIO(glb.content), file_type="glb")
        origin = [float(glb.headers[f"X-Origin-{k}"]) for k in ("Lon", "Lat", "Height")]
        assert scene.metadata["origin"] == origin == pytest.approx([105.905, 20.6, 12], abs=1e-6)
        directory = settings.data_dir / "drawing" / key
        revision = directory / (directory / "current").read_text()
        assert glb.content == (revision / "corridor.glb").read_bytes()
        rows = json.loads((revision / "cut_fill.json").read_bytes())
        assert (rows[0]["delta"] is None) == missing_dem

        items = client.get(url + "/violations?include_info=true").json()
        assert [v for v in items if v["severity"] == "info"] == body["advisories"]
        for v in items:
            assert all(
                102.1 <= x <= 109.5 and 8.4 <= y <= 23.4 and 0 < z < 50
                for x, y, z in v["geometry"]["coordinates"]
            )
        geo = {v["rule_id"] for v in items if v["rule_id"].startswith("G-")}
        if missing_dem:
            assert geo == {"G-CROSS"}
            assert any("Không đọc được DEM" in w for w in body["model"]["source"]["warnings"])
        else:
            assert geo == {"G-CROSS", "G-ROW", "G-CUTFILL"}
