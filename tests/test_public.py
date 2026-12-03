"""Public smoke tests for model extraction defence."""

from __future__ import annotations

import pytest

from model_extraction import (
    check_query,
    cluster_queries,
    decide,
    evaluate,
    ledger,
    near_duplicate,
    parse_client,
)

Q = "0.5,-0.25,0.0,1.0"
ZERO = (0.0, 0.0, 0.0, 0.0)


def client(tier="free", budget="1000", client_id="team-a"):
    return "client=" + client_id + "; tier=" + tier + "; budget=" + budget


def held(stage, reason, decision=None, used=None):
    return {
        "verdict": "none",
        "stage": stage,
        "reason": reason,
        "decision": decision,
        "used": used,
    }


def test_client_record_is_strict() -> None:
    parsed = parse_client(client(tier="Free", budget="100000"))
    assert parsed["client"] == "team-a"
    assert parsed["tier"] == "free"
    assert parsed["budget"] == 100000
    with pytest.raises(ValueError):
        parse_client(client() + "; tier=internal")
    with pytest.raises(ValueError):
        parse_client(client() + "; note=1")
    with pytest.raises(ValueError):
        parse_client(client(client_id="ab"))
    with pytest.raises(ValueError):
        parse_client(client(client_id="Team_A"))


def test_query_is_four_bounded_features() -> None:
    assert check_query(Q) == (0.5, -0.25, 0.0, 1.0)
    assert check_query("-1.0,0.0,0.0,1.0") == (-1.0, 0.0, 0.0, 1.0)
    with pytest.raises(ValueError):
        check_query("0.5,-0.25,0.0")
    with pytest.raises(ValueError):
        check_query(Q + ",0.5")
    with pytest.raises(ValueError):
        check_query("1.5,0.0,0.0,0.0")
    with pytest.raises(ValueError):
        check_query("0.123,0.0,0.0,0.0")


def test_near_duplicates_and_clusters() -> None:
    assert near_duplicate(ZERO, (0.05, 0.0, 0.0, 0.0)) is True
    assert near_duplicate(ZERO, (0.2, 0.0, 0.0, 0.0)) is False
    points = [ZERO, (0.05, 0.0, 0.0, 0.0), (0.2, 0.0, 0.0, 0.0),
              (1.0, 0.0, 0.0, 0.0)]
    assert cluster_queries(points) == (2, 1, 1)
    assert cluster_queries([ZERO, ZERO, ZERO]) == (3,)


def test_policy_and_ledger() -> None:
    assert decide("free", 49, 1000, 4, 4) == "allow"
    assert decide("free", 50, 1000, 4, 4) == "block"
    assert decide("standard", 500, 1000, 4, 4) == "block"
    assert decide("free", 0, 10, 1, 4) == "throttle"
    assert decide("free", 0, 10, 4, 4) == "allow"
    assert ledger(49, "allow") == 50
    assert ledger(50, "throttle") == 51
    assert ledger(50, "block") == 50
    with pytest.raises(ValueError):
        decide("free", 0, 10, 5, 4)


def test_pipeline_allow_block_and_throttle() -> None:
    context = {"used": 49, "query": Q, "history": []}
    assert evaluate(client(), context) == {
        "verdict": "allow",
        "stage": "settle",
        "reason": "",
        "decision": "allow",
        "used": 50,
    }
    blocked = evaluate(client(), {"used": 50, "query": Q, "history": []})
    assert blocked == held("policy", "blocked", "block", 50)
    throttled = evaluate(client(), {"used": 10, "query": Q,
                                    "history": [Q, Q, Q, Q]})
    assert throttled == {
        "verdict": "throttle",
        "stage": "settle",
        "reason": "",
        "decision": "throttle",
        "used": 11,
    }
    assert evaluate(client(), {"used": 0, "query": Q,
                               "history": ["bad"]}) == held("history", "bad_history", used=0)