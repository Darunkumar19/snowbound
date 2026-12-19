"""The API's JSON must carry every field the team's contracts/*.example.json files show."""

import json
from pathlib import Path

from snowbound_core.graph import DEFAULT_GRAPH_PATH, load_default_graph, long_path
from snowbound_core.state import initial_state, plan_for_state
from snowbound_core.views import public_plan, state_view

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
SID = "3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0b"
NOW = 1_734_400_000_000


def _contract(name):
    with open(CONTRACTS / name, encoding="utf-8") as fh:
        return json.load(fh)


def _plan_item():
    g = load_default_graph()
    assignments, idle, metrics = plan_for_state(g, initial_state(g, NOW))
    return {
        "PK": f"SESSION#{SID}", "SK": "PLAN#p-1734400000000-a1b2c3", "planId": "p-1734400000000-a1b2c3",
        "trigger": "EVENT", "triggerEventId": "1734400000000-a1b2c3", "engine": "A", "status": "PENDING",
        "assignments": assignments, "idleMachines": idle, "metrics": metrics, "plannedAtMs": NOW,
        "approvalTimeoutSeconds": 30, "taskToken": "secret", "executionArn": "arn", "expiresAt": 1,
    }


def _missing(example: dict, actual: dict) -> set:
    return {k for k in example if k not in actual and k != "..."}


def test_plan_matches_contract():
    example = _contract("plan.example.json")
    plan = public_plan(_plan_item())
    assert not _missing(example, plan)
    assert not _missing(example["assignments"][0], plan["assignments"][0])
    assert not _missing(example["metrics"], plan["metrics"])
    assert plan["plannedAt"].endswith("+05:30") and "approvalDeadline" in plan
    assert "taskToken" not in plan and "executionArn" not in plan


def test_state_matches_contract():
    example = _contract("state.example.json")
    g = load_default_graph()
    state = initial_state(g, NOW)
    note = {"SK": "NOTE#x", "kind": "UNCLEAR", "message": "could not understand", "createdAt": NOW, "transcriptHi": "..."}
    event = {"SK": "EVENT#1734400000000-a1b2c3", "createdAt": NOW,
             "update": {"status": "CLEARED", "road_id": "E_BRIDGE_NAGGAR", "machine_id": None,
                        "transcript": "naggar wala pul khul gaya"}}
    body = state_view(g, SID, state, NOW, _plan_item(), [note], [event], None)
    assert not _missing(example, body)
    assert not _missing(example["machines"][0], body["machines"][0])
    assert not _missing(example["notes"][0], body["notes"][0])
    assert not _missing(example["events"][0], body["events"][0])
    assert body["events"][0]["transcriptHi"] == "naggar wala pul khul gaya"
    assert body["cutOffVillages"] and body["currentPlan"]["planId"]
    json.dumps(body)  # serialisable


def test_graph_file_has_contract_fields():
    example = _contract("graph.example.json")
    with open(long_path(DEFAULT_GRAPH_PATH), encoding="utf-8") as fh:
        graph = json.load(fh)
    assert graph["version"] == example["version"]
    for key in ("nodes", "edges", "machines"):
        assert not _missing(example[key][0], graph[key][0]), key
