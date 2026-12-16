import json
from io import BytesIO

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import RoadModel, Violation, pipeline
from app.drawing.parsers.landxml import LandXMLError
from app.drawing.samples import DEFAULT_DIR, build_model
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user


def test_process(settings: Settings, db: Session) -> None:
    make_user(db, "designer", "contributor")
    make_user(db, "reader", "viewer")
    root = "/drawing/projects"
    with TestClient(create_app(settings)) as client:
        headers = login_headers(client, "designer")
        reader = login_headers(client, "reader")
        project = build_model().project
        created = client.post(root, headers=headers, json=project.model_dump())
        assert created.status_code == 201
        key = created.json()["id"]
        url = f"{root}/{key}"
        assert client.get(f"{root}/missing/model", headers=headers).status_code == 404
        assert client.post(url + "/process", headers=headers).status_code == 409
        assert client.post(url + "/process", headers=reader).status_code == 403
        for name in ("tuyen_mau.xml", "tuyen_sach.xml"):
            data = (DEFAULT_DIR / name).read_bytes()
            uploaded = client.post(url + "/files", headers=headers, files={"file": (name, data)})
            assert uploaded.status_code == 200
            assert client.get(url + "/violations", headers=reader).status_code == 409
            response = client.post(url + "/process", headers=headers)
            assert response.status_code == 200
            job = client.get(f"/jobs/{response.json()['job_id']}", headers=reader)
            assert job.json()["status"] == "succeeded"
            body = client.get(url + "/model", headers=reader).json()
            model = RoadModel.model_validate(body["model"])
            assert model.project == project and model.source.file == name
            assert len(model.alignment.horizontal) == 9
            assert body["centerline"]["coordinates"][0] == body["km_posts"][0]["coordinates"]
            items = [
                Violation.model_validate(v) for v in client.get(url + "/violations", headers=reader).json()
            ]
            answers = (
                json.loads((DEFAULT_DIR / "expected_violations.json").read_text())
                if name == "tuyen_mau.xml"
                else []
            )
            assert len(items) == len(answers)
            for case in answers:
                assert any(
                    v.rule_id == case["rule_id"]
                    and v.sta_from <= case["sta_to"]
                    and v.sta_to >= case["sta_from"]
                    for v in items
                )
            report = client.get(url + "/report.xlsx", headers=reader)
            assert report.headers["content-type"].endswith("spreadsheetml.sheet")
            wb = load_workbook(BytesIO(report.content))
            assert wb.active.max_row == len(items) + 1 + bool(items)
            wb.close()
        invalid = client.post(url + "/files", headers=headers, files={"file": ("bad.xml", b"<LandXML/>")})
        assert invalid.status_code == 200
        failed = client.post(url + "/process", headers=headers).json()
        assert client.get(f"/jobs/{failed['job_id']}", headers=reader).json()["status"] == "failed"
        assert client.get(url + "/report.xlsx", headers=reader).status_code == 409
        assert (settings.data_dir / "drawing" / key / "project.json").exists()


def test_upload_isolation() -> None:
    store = pipeline.FakeStorage()
    key = pipeline.create(store, build_model().project)
    pipeline.upload(store, key, "sample.xml", (DEFAULT_DIR / "tuyen_mau.xml").read_bytes())
    old = pipeline.current(store, key)
    pipeline.upload(store, key, "invalid.xml", b"<LandXML/>")
    pipeline.process_project(store, key, old)
    with pytest.raises(LandXMLError):
        pipeline.process_project(store, key, pipeline.current(store, key))
    with pytest.raises(FileNotFoundError):
        pipeline.result_for(store, key)
