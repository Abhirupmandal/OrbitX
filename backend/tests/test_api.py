"""Tests for the FastAPI HTTP layer.

The API is a thin, read-mostly surface over the deterministic backend and must
never invent autonomous decisions, safety outcomes, or telemetry (AGENTS.md §8).
These tests assert that every endpoint returns machine-readable records that
trace to authoritative backend state or recorded events.

The test client uses dependency overrides so no file-backed database is ever
touched: ``get_application`` resolves to the per-test ``app`` fixture and
``get_db`` resolves to the per-test in-memory ``session`` fixture. The
``TestClient`` is used WITHOUT the context manager so the startup lifespan
(schema creation against the file DB) is skipped.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_application, get_db, get_twin_service
from app.api.main import create_app
from app.application.scenarios import nominal_observation_seed


@pytest.fixture()
def client(app, session) -> TestClient:  # noqa: ANN001
    """A FastAPI test client wired to the in-memory app/session fixtures."""
    fastapi_app = create_app()
    fastapi_app.dependency_overrides[get_application] = lambda: app
    fastapi_app.dependency_overrides[get_db] = lambda: session
    fastapi_app.dependency_overrides[get_twin_service] = lambda: app.twin_service
    with TestClient(fastapi_app) as c:
        yield c
    fastapi_app.dependency_overrides.clear()


# --------------------------------------------------------------------------- #
# Meta / health
# --------------------------------------------------------------------------- #
def test_root_returns_backend_metadata(client) -> None:
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "orbit-x-backend"
    assert "version" in body
    assert body["docs"] == "/docs"


def test_health_endpoint(client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "version" in body
    assert "uptime" in body


# --------------------------------------------------------------------------- #
# Tool catalog
# --------------------------------------------------------------------------- #
def test_list_tools_returns_eight_tools(client) -> None:
    response = client.get("/tools")
    assert response.status_code == 200
    tools = response.json()
    assert len(tools) == 8
    names = {t["name"] for t in tools}
    assert "get_spacecraft_state" in names
    assert "point_spacecraft" in names
    assert "capture_image" in names


def test_get_tool_describes_risk_class(client) -> None:
    response = client.get("/tools/point_spacecraft")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "point_spacecraft"
    assert body["risk_class"] == "STATE_CHANGING"
    assert body["read_only"] is False
    assert "properties" in body["parameters"]


def test_get_unknown_tool_404(client) -> None:
    response = client.get("/tools/no_such_tool")
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# Agents
# --------------------------------------------------------------------------- #
def test_list_agents(client) -> None:
    response = client.get("/agents")
    assert response.status_code == 200
    agents = response.json()
    ids = {a["agent_id"] for a in agents}
    assert {"agent.mission", "agent.orbit", "agent.power"} <= ids


def test_get_agent_describes_permissions(client) -> None:
    # Canonical enum convention: every domain enum except GateStage serializes
    # UPPERCASE, so the agent status/health are "ACTIVE"/"HEALTHY" on the wire.
    response = client.get("/agents/agent.mission")
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "mission_planning"
    assert "point_spacecraft" in body["allowed_tools"]
    assert body["risk_ceiling"] == "STATE_CHANGING"
    assert body["status"] == "ACTIVE"
    assert body["health"] == "HEALTHY"


def test_get_unknown_agent_404(client) -> None:
    response = client.get("/agents/agent.ghost")
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# Simulation endpoints (read-only)
# --------------------------------------------------------------------------- #
def _state_payload() -> dict:
    return nominal_observation_seed().spacecraft.model_dump(mode="json")


def test_simulate_run_predicts_action(client) -> None:
    response = client.post(
        "/simulation/run",
        json={
            "state": _state_payload(),
            "tool_name": "point_spacecraft",
            "parameters": {"target_id": "T1"},
            "horizon_s": 60.0,
            "step_s": 10.0,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "COMPLETED"
    assert body["synthetic"] is True
    assert body["predicted_states"]
    assert any(o["kind"] == "action" and o["applied"] for o in body["action_outcomes"])


def test_simulate_run_rejects_bad_state(client) -> None:
    payload = _state_payload()
    payload["power"]["battery_soc"] = 2.0  # invalid -> fail closed
    response = client.post("/simulation/run", json={"state": payload})
    assert response.status_code == 422


def test_validate_action_approves_read_only(client) -> None:
    response = client.post(
        "/simulation/validate",
        json={
            "state": _state_payload(),
            "tool_name": "get_spacecraft_state",
            "parameters": {},
            "requesting_agent": "agent.mission",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "APPROVED"
    # The gate record includes the full stage trail.
    assert body["checks"]


def test_validate_action_rejects_unknown_tool(client) -> None:
    response = client.post(
        "/simulation/validate",
        json={
            "state": _state_payload(),
            "tool_name": "no_such_tool",
            "parameters": {},
            "requesting_agent": "agent.mission",
        },
    )
    assert response.status_code == 422


def test_validate_action_denies_permissionless_agent(client) -> None:
    # There is deliberately no "system" escape hatch: an unknown agent fails
    # closed at the permission stage (AGENTS.md §4, §8).
    response = client.post(
        "/simulation/validate",
        json={
            "state": _state_payload(),
            "tool_name": "point_spacecraft",
            "parameters": {"target_id": "T1"},
            "requesting_agent": "agent.ghost",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "REJECTED"
    # GateStage is the one canonical enum whose values are lowercase.
    assert body["rejected_stage"] == "permission"


# --------------------------------------------------------------------------- #
# Scenarios / experiments
# --------------------------------------------------------------------------- #
def test_list_scenarios(client) -> None:
    response = client.get("/scenarios")
    assert response.status_code == 200
    names = [s["name"] for s in response.json()]
    assert names == ["fault_recovery", "low_battery_observation", "nominal_observation"]


def test_run_scenario_returns_experiment_record(client) -> None:
    response = client.post("/scenarios/run", json={"name": "nominal_observation"})
    assert response.status_code == 200
    run = response.json()
    assert run["scenario"] == "nominal_observation"
    assert run["mission_success"] is True
    assert run["mission_status"] == "COMPLETED"
    assert run["agents_selected"]


def test_run_scenario_persists_when_requested(client) -> None:
    response = client.post(
        "/scenarios/run", json={"name": "nominal_observation", "persist": True}
    )
    assert response.status_code == 200
    run = response.json()
    assert run["experiment_id"]
    # The persisted mission must be queryable through the read-only missions API.
    missions = client.get("/missions").json()
    assert any(m["mission_id"] for m in missions)


def test_run_unknown_scenario_404(client) -> None:
    response = client.post("/scenarios/run", json={"name": "no_such_scenario"})
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# Missions and events (read-only over persisted rows)
# --------------------------------------------------------------------------- #
def test_mission_endpoints_return_persisted_rows(client) -> None:
    client.post("/scenarios/run", json={"name": "nominal_observation", "persist": True})
    missions = client.get("/missions").json()
    assert len(missions) == 1
    mission_id = missions[0]["mission_id"]
    detail = client.get(f"/missions/{mission_id}")
    assert detail.status_code == 200
    assert detail.json()["mission_id"] == mission_id


def test_get_unknown_mission_404(client) -> None:
    response = client.get("/missions/nonexistent")
    assert response.status_code == 404


def test_events_endpoint_returns_append_only_trail(client) -> None:
    client.post("/scenarios/run", json={"name": "nominal_observation", "persist": True})
    events = client.get("/events").json()
    types = {e["type"] for e in events}
    assert "MISSION_STARTED" in types
    assert "MISSION_COMPLETED" in types


def test_events_can_be_filtered_by_type(client) -> None:
    client.post("/scenarios/run", json={"name": "nominal_observation", "persist": True})
    events = client.get("/events", params={"event_type": "MISSION_COMPLETED"}).json()
    assert events
    assert all(e["type"] == "MISSION_COMPLETED" for e in events)


# --------------------------------------------------------------------------- #
# Digital Twin API (Phase 2 §11)
# --------------------------------------------------------------------------- #
_NOMINAL_TELEMETRY: dict[str, float] = {
    "orbit_altitude_m": 600_000.0,
    "orbit_phase_rad": 0.5,
    "battery_soc": 0.90,
    "battery_energy_wh": 900.0,
    "generation_w": 120.0,
    "consumption_w": 30.0,
    "thermal_temperature_k": 290.0,
    "comms_latency_s": 0.2,
    "payload_images_captured": 3.0,
}

_TS = "2026-09-11T00:00:00Z"


def test_twin_summary_returns_baseline(client) -> None:
    response = client.get("/twin/SC-API")
    assert response.status_code == 200
    body = response.json()
    assert body["spacecraft_id"] == "SC-API"
    assert body["version"] == 0
    assert body["mode"] == "NOMINAL"
    assert body["overall_health"] == "NOMINAL"
    assert body["active_faults"] == 0
    assert body["deviation_count"] == 0
    assert body["snapshot_count"] == 1  # immutable baseline snapshot
    assert body["last_telemetry_id"] is None


def test_twin_state_endpoint_exposes_authoritative_state(client) -> None:
    response = client.get("/twin/SC-API/state")
    assert response.status_code == 200
    body = response.json()
    assert body["spacecraft_id"] == "SC-API"
    assert body["state"]["orbit"]["altitude_m"] == 600_000.0
    assert body["state"]["power"]["battery_soc"] == 0.90
    assert body["state"]["payload"]["images_captured"] == 0


def test_twin_ingest_valid_telemetry_evolves_state(client) -> None:
    response = client.post(
        "/twin/SC-API/ingest",
        json={"measurements": _NOMINAL_TELEMETRY, "timestamp": _TS, "sequence": 1},
    )
    assert response.status_code == 200
    assessment = response.json()
    assert assessment["verdict"] == "VALID"
    assert assessment["telemetry_id"]

    summary = client.get("/twin/SC-API").json()
    assert summary["version"] == 1
    assert summary["last_telemetry_id"] == assessment["telemetry_id"]
    assert summary["telemetry_quality"] == "VALID"
    assert summary["snapshot_count"] == 2  # baseline + version-1 snapshot


def test_twin_ingest_out_of_range_is_recorded_not_authoritative(client) -> None:
    packet = {**_NOMINAL_TELEMETRY, "battery_soc": 1.5}  # outside [0.0, 1.0]
    response = client.post(
        "/twin/SC-API/ingest",
        json={"measurements": packet, "timestamp": _TS, "sequence": 1},
    )
    assert response.status_code == 200
    assessment = response.json()
    assert assessment["verdict"] == "OUT_OF_RANGE"
    assert any("battery_soc" in p for p in assessment["problems"])

    # Quality gating: the out-of-range measurement must NOT touch authoritative
    # state, while valid measurements still evolve the twin (AGENTS.md §8).
    state = client.get("/twin/SC-API/state").json()
    assert state["state"]["power"]["battery_soc"] == 0.90
    assert state["state"]["payload"]["images_captured"] == 3


def test_twin_ingest_bad_payload_rejected_422(client) -> None:
    response = client.post(
        "/twin/SC-API/ingest",
        json={"measurements": {"battery_soc": "high"}, "timestamp": _TS},
    )
    assert response.status_code == 422


def test_twin_health_endpoint_reports_all_subsystems(client) -> None:
    response = client.get("/twin/SC-API/health")
    assert response.status_code == 200
    reports = response.json()
    assert set(reports) == {
        "ORBIT",
        "ATTITUDE",
        "POWER",
        "THERMAL",
        "COMMUNICATION",
        "PAYLOAD",
    }
    assert all(r["health"] == "NOMINAL" for r in reports.values())


def test_twin_low_battery_ingest_activates_fault_and_safe_mode(client) -> None:
    packet = {**_NOMINAL_TELEMETRY, "battery_soc": 0.10}
    response = client.post(
        "/twin/SC-API/ingest",
        json={"measurements": packet, "timestamp": _TS, "sequence": 1},
    )
    assert response.status_code == 200

    summary = client.get("/twin/SC-API").json()
    assert summary["mode"] == "SAFE"
    assert summary["overall_health"] == "FAULT"
    assert summary["active_faults"] == 1

    faults = client.get("/twin/SC-API/faults").json()
    assert faults[0]["fault_type"] == "LOW_BATTERY"
    assert faults[0]["resolved"] is False


def test_twin_deviations_detected_from_state(client) -> None:
    packet = {**_NOMINAL_TELEMETRY, "thermal_temperature_k": 400.0}
    client.post(
        "/twin/SC-API/ingest",
        json={"measurements": packet, "timestamp": _TS, "sequence": 1},
    )
    deviations = client.get("/twin/SC-API/deviations").json()
    kinds = {d["kind"] for d in deviations}
    assert "TEMPERATURE_OUT_OF_RANGE" in kinds


def test_twin_snapshot_and_replay(client) -> None:
    created = client.post("/twin/SC-API/snapshots", json={"timestamp": _TS})
    assert created.status_code == 200
    snapshot = created.json()
    assert snapshot["snapshot_id"]
    assert snapshot["version"] == 0
    assert snapshot["sim_time_s"] == 0.0

    snapshots = client.get("/twin/SC-API/snapshots").json()
    assert len(snapshots) == 2  # baseline + explicit snapshot

    replay = client.post("/twin/SC-API/replay", json={"to_s": 1.0})
    assert replay.status_code == 200
    body = replay.json()
    assert body["power"]["battery_soc"] == 0.90
    assert "orbit" in body


def test_twin_replay_requires_positive_time(client) -> None:
    response = client.post("/twin/SC-API/replay", json={"to_s": 0.0})
    assert response.status_code == 422
