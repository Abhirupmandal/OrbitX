"""Unit tests for the platform layer: ids, events, errors, config."""
from __future__ import annotations

import time

from app.platform.events import EventBus, utc_now_iso
from app.platform.ids import new_ulid

_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def _ulid_timestamp_ms(ulid: str) -> int:
    """Decode the 48-bit millisecond timestamp prefix of a lowercase ULID."""
    value = 0
    for char in ulid[:10]:
        value = value * 32 + _ALPHABET.index(char)
    return value


def test_new_ulid_unique_and_sortable() -> None:
    a, b = new_ulid(), new_ulid()
    assert a != b
    assert len(a) == 26  # Crockford base32 ULID
    # ULIDs carry a millisecond timestamp prefix that is monotonic and near now.
    now_ms = int(time.time() * 1000)
    assert abs(_ulid_timestamp_ms(a) - now_ms) < 5000
    assert _ulid_timestamp_ms(b) >= _ulid_timestamp_ms(a)


def test_ulid_charset_is_crockford() -> None:
    ulid = new_ulid()
    allowed = set(_ALPHABET)
    assert set(ulid) <= allowed


def test_utc_now_iso_zulu() -> None:
    ts = utc_now_iso()
    assert ts.endswith("Z")
    assert "T" in ts


def test_event_bus_emits_in_order() -> None:
    bus = EventBus(trace_id="trace-1")
    e1 = bus.emit("SAFETY_CHECK_STARTED", subsystem="SAFETY", component="gate", mission_id="m1")
    e2 = bus.emit("ACTION_EXECUTED", subsystem="EXECUTION", component="gate", mission_id="m1")
    assert e1.sequence == 0
    assert e2.sequence == 1
    events = bus.events()
    assert [e.sequence for e in events] == [0, 1]
    assert all(e.trace_id == "trace-1" for e in events)


def test_event_bus_persists_to_session(session) -> None:  # noqa: ANN001
    from app.platform import orm

    bus = EventBus(trace_id="trace-p", session=session, persist=True)
    bus.emit(
        "SIMULATION_COMPLETED",
        subsystem="SIMULATION",
        component="svc",
        mission_id="m2",
        payload={"synthetic": True},
    )
    session.flush()
    row = session.query(orm.EventRow).one()
    assert row.trace_id == "trace-p"
    assert row.type == "SIMULATION_COMPLETED"
    assert row.payload["synthetic"] is True
    assert row.severity == "INFO"
    assert row.source_subsystem == "SIMULATION"
    assert row.source_component == "svc"


def test_error_hierarchy_codes() -> None:
    from app.platform.errors import (
        ActionRejectedError,
        ConfigurationError,
        ExecutionFailure,
        NotFoundError,
        OrbitXError,
        ValidationFailure,
    )

    assert ConfigurationError("x").code == "CONFIG_ERROR"
    assert NotFoundError("x").code == "NOT_FOUND"
    assert ValidationFailure("x").code == "VALIDATION_FAILED"
    assert ActionRejectedError("x", stage="POLICY", reason="low battery").code == "ACTION_REJECTED"
    assert ExecutionFailure("x").code == "EXECUTION_FAILED"
    assert issubclass(ConfigurationError, OrbitXError)
    assert issubclass(NotFoundError, OrbitXError)
    assert issubclass(ValidationFailure, OrbitXError)
    assert issubclass(ActionRejectedError, OrbitXError)
    assert issubclass(ExecutionFailure, OrbitXError)


def test_action_rejected_error_metadata() -> None:
    from app.platform.errors import ActionRejectedError

    err = ActionRejectedError("nope", stage="SIMULATION", reason="constraint", details={"k": "v"})
    assert err.stage == "SIMULATION"
    assert err.reason == "constraint"
    assert err.code == "ACTION_REJECTED"
    d = err.to_dict()
    assert d["code"] == "ACTION_REJECTED"
    # stage and reason are merged into details by to_dict().
    assert d["details"]["stage"] == "SIMULATION"
    assert d["details"]["reason"] == "constraint"
    assert d["details"]["k"] == "v"


def test_settings_defaults() -> None:
    from app.platform.config import Settings

    s = Settings()
    assert s.emergency_battery_soc == 0.15
    assert s.operational_battery_soc == 0.30
    assert s.database_url == "sqlite:///./orbitx.db"
    assert s.human_approval_enabled is True
