"""Check structural relationships of the synthetic PlainXML files offline."""

import json
from pathlib import Path
from xml.etree import ElementTree

import pytest

ROOT = Path(__file__).resolve().parents[2] / "samples/traffic/g4-01-network"


def read_items(suffix, root_tag, item):
    root = ElementTree.parse(ROOT / f"junction.{suffix}.xml").getroot()
    assert root.tag == root_tag
    assert all(child.tag == item for child in root)
    return [child.attrib for child in root]


def check_turn(edge_index, turn):
    incoming, outgoing = edge_index[turn["from"]], edge_index[turn["to"]]
    assert incoming["to"] == outgoing["from"] == "center"
    assert incoming["from"] != outgoing["to"]
    assert 0 <= int(turn["fromLane"]) < int(incoming["numLanes"])
    assert 0 <= int(turn["toLane"]) < int(outgoing["numLanes"])
    return incoming["from"], outgoing["to"]


def test_declared_offline_network_has_expected_turns_and_lane_indices():
    nodes = read_items("nod", "nodes", "node")
    edges = read_items("edg", "edges", "edge")
    turns = read_items("con", "connections", "connection")
    assert len(nodes) == 4
    assert {x["id"] for x in nodes} == {"center", "arm_a", "arm_b", "arm_c"}
    edge_index = {x["id"]: x for x in edges}
    assert len(edges) == len(edge_index) == 6
    for name in ("arm_a", "arm_b", "arm_c"):
        for edge, endpoints in [
            (edge_index[f"{name}_in"], (name, "center")),
            (edge_index[f"{name}_out"], ("center", name)),
        ]:
            assert (edge["from"], edge["to"]) == endpoints
            assert int(edge["numLanes"]) >= 1
    assert len(turns) == 5
    assert {check_turn(edge_index, turn) for turn in turns} == {
        ("arm_a", "arm_b"), ("arm_a", "arm_c"), ("arm_b", "arm_a"),
        ("arm_b", "arm_c"), ("arm_c", "arm_a"),
    }


@pytest.mark.parametrize(
    "mutation", [{"fromLane": "99"}, {"toLane": "-1"}, {"from": "arm_a_out"}, {"to": "arm_a_out"}]
)
def test_connection_validation_detects_out_of_range_wrong_direction_and_uturn(mutation):
    edges = read_items("edg", "edges", "edge")
    turn = {"from": "arm_a_in", "to": "arm_b_out", "fromLane": "0", "toLane": "0"}
    with pytest.raises(AssertionError):
        check_turn({x["id"]: x for x in edges}, {**turn, **mutation})


def test_metadata_cannot_pass_for_existing_road_network():
    meta = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert meta["synthetic"] is True
    assert meta["network_revision"] == "synthetic-junction-r1"
    assert meta["traffic_engineer_review"] is None
    assert meta["signals"] is None and meta["survey_date"] is None
