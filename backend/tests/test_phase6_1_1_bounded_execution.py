"""Phase 6.1.1 Bounded Inference Execution & Timeout Isolation tests."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi.testclient import TestClient

from app.ai.context import ContextAssembler
from app.ai.formation import MultiAgentOrchestrator
from app.ai.model import ChatMessage, FinishReason, InferenceRequest, InferenceResponse, ModelRef, OllamaModelAdapter
from app.ai.routing import (
    BoundedInferenceExecutor,
    HardwareBudget,
    HardwareBudgetEnforcer,
    MockModelProvider,
    run_in_isolated_process,
)
from app.api.dependencies import get_application, reset_application
from app.api.main import create_app
from app.application.container import build_application
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.domain.spacecraft import (
    AttitudeState,
    CommunicationState,
    OrbitState,
    PayloadState,
    PowerState,
    SpacecraftState,
    ThermalState,
)
from app.platform import orm
from app.platform.config import get_settings
from app.platform.db import get_session_factory, reset_engine
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.security.auth import OperatorRole, hash_password


class _SlowNonCancellableProvider:
    """Top-level picklable provider that sleeps past timeout and ignores cancellation."""

    def __init__(self, sleep_s: float = 5.0) -> None:
        self._sleep_s = sleep_s
        self._ref = ModelRef(provider="mock", model="slow-hung", version="1.0")

    def infer(self, request: InferenceRequest) -> InferenceResponse:
        time.sleep(self._sleep_s)
        return InferenceResponse(
            content={"ok": True},
            model_ref=self._ref,
            finish_reason=FinishReason.STOP,
        )


def _hung_infinite_worker() -> str:
    while True:
        time.sleep(0.1)


def _fast_worker(value: int) -> int:
    return value * 2


def _state() -> SpacecraftState:
    return SpacecraftState(
        spacecraft_id="SC-1",
        timestamp=utc_now_iso(),
        sim_time_s=100.0,
        orbit=OrbitState(
            altitude_m=550_000.0, inclination_rad=0.9, period_s=5700.0, phase_rad=0.5, epoch_s=100.0
        ),
        attitude=AttitudeState(),
        power=PowerState(
            battery_soc=0.85,
            battery_capacity_wh=1000.0,
            battery_energy_wh=850.0,
            generation_w=120.0,
            consumption_w=60.0,
        ),
        thermal=ThermalState(temperature_k=293.0, limit_k=330.0),
        comms=CommunicationState(bandwidth_bps=1_000_000.0, latency_s=0.1),
        payload=PayloadState(),
    )


def _mission() -> Mission:
    return Mission(
        mission_id=new_ulid(),
        spacecraft_id="SC-1",
        goal=MissionGoal(objective="Observe target T1", target_id="T1"),
        constraints=MissionConstraints(min_battery_soc=0.30),
        created_at=utc_now_iso(),
    )


def test_provider_native_timeout_ollama(monkeypatch) -> None:
    def _raise_timeout(*args, **kwargs):
        raise httpx.ReadTimeout("simulated ollama socket timeout")

    monkeypatch.setattr(httpx.Client, "post", _raise_timeout)
    adapter = OllamaModelAdapter(model="qwen2.5:1.5b")
    executor = BoundedInferenceExecutor()
    req = InferenceRequest(messages=[ChatMessage(role="user", content="{}")], timeout_s=0.2)

    res = executor.execute_provider(provider="ollama", adapter=adapter, request=req)
    assert res.succeeded is False
    assert res.timed_out is True
    assert res.execution_boundary == "NATIVE_TIMEOUT"
    assert res.termination_outcome == "NATIVE_TIMEOUT"
    assert res.response is not None
    assert res.response.finish_reason == FinishReason.ERROR


def test_isolated_process_terminates_hung_and_non_cancellable_workers() -> None:
    t0 = time.perf_counter()
    hung_res = run_in_isolated_process(_hung_infinite_worker, timeout_s=0.25)
    elapsed = time.perf_counter() - t0
    assert hung_res.succeeded is False
    assert hung_res.timed_out is True
    assert hung_res.terminated is True
    assert hung_res.execution_boundary == "PROCESS_ISOLATED"
    assert hung_res.termination_outcome in {"PROCESS_TERMINATED", "PROCESS_KILLED"}
    assert elapsed < 3.0

    # Provider ignoring cancellation via BoundedInferenceExecutor
    executor = BoundedInferenceExecutor()
    slow_provider = _SlowNonCancellableProvider(sleep_s=10.0)
    req = InferenceRequest(messages=[ChatMessage(role="user", content="{}")], timeout_s=0.25)
    t1 = time.perf_counter()
    prov_res = executor.execute_provider(
        provider="mock",
        adapter=slow_provider,
        request=req,
        force_process_isolation=True,
    )
    assert prov_res.timed_out is True
    assert prov_res.terminated is True
    assert (time.perf_counter() - t1) < 3.0

    # Fast isolated worker succeeds normally
    ok_res = run_in_isolated_process(_fast_worker, 21, timeout_s=5.0)
    assert ok_res.succeeded is True
    assert ok_res.result == 42


def test_concurrent_isolated_timeouts_and_repeated_timeouts_no_leak() -> None:
    executor = BoundedInferenceExecutor()
    fast = MockModelProvider()
    slow = _SlowNonCancellableProvider(sleep_s=8.0)

    def _run(idx: int) -> bool:
        if idx % 2 == 0:
            r = executor.execute_provider(
                provider="mock",
                adapter=fast,
                request=InferenceRequest(messages=[ChatMessage(role="user", content="{}")], timeout_s=5.0),
                force_process_isolation=True,
            )
            return r.succeeded
        r = executor.execute_provider(
            provider="mock",
            adapter=slow,
            request=InferenceRequest(messages=[ChatMessage(role="user", content="{}")], timeout_s=0.25),
            force_process_isolation=True,
        )
        return r.timed_out and r.terminated

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_run, range(4)))
    assert all(outcomes)

    # Repeated sequential timeouts leave no active reservations
    enforcer = HardwareBudgetEnforcer(HardwareBudget(max_model_calls=10, max_concurrent_requests=1))
    for _ in range(3):
        resv = enforcer.try_reserve(estimated_tokens=100)
        assert resv.granted is True
        r = run_in_isolated_process(_hung_infinite_worker, timeout_s=0.15)
        assert r.timed_out is True and r.terminated is True
        # Exactly-once release check: second release call must be a no-op
        snap1 = enforcer.release(resv, actual_tokens=0)
        snap2 = enforcer.release(resv, actual_tokens=0)
        assert snap1["active_concurrent"] == 0
        assert snap2["active_concurrent"] == 0
        assert snap1["tokens_used"] == snap2["tokens_used"] == 0


def test_orchestrator_bounded_shutdown_on_hung_specialist_and_trace_persistence(tmp_path, monkeypatch) -> None:
    app = build_application()
    st = _state()
    m = _mission()
    ctx = ContextAssembler().assemble(state=st, mission=m)
    rt = app.build_runtime(mission_id=m.mission_id, persist=False)
    orch = MultiAgentOrchestrator(tool_registry=app.registry)

    release_hung = threading.Event()
    orig_run_task = orch._specialists.run_task

    def _hung_orbit(*args, **kwargs):
        agent_def = kwargs["agent_def"]
        if agent_def.agent_id == "agent.orbit_analysis":
            release_hung.wait(timeout=5.0)
        return orig_run_task(*args, **kwargs)

    monkeypatch.setattr(orch._specialists, "run_task", _hung_orbit)

    t0 = time.perf_counter()
    trace, proposal = orch.run(
        context=ctx,
        state=st,
        mission=m,
        gate=rt.gate,
        tool_ctx=rt.ctx,
        hardware_budget=HardwareBudget(max_inference_time_s=0.15),
    )
    elapsed = time.perf_counter() - t0
    release_hung.set()

    # Orchestrator did NOT wait 5s for the hung thread on shutdown
    assert elapsed < 1.5
    assert proposal.requires_human_approval is True
    assert st.attitude.pointing_target == "nadir"

    timeout_traces = [mt for mt in trace.model_traces if mt.get("status") == "TIMEOUT"]
    assert len(timeout_traces) >= 1
    assert timeout_traces[0]["fallback_used"] is True
    assert timeout_traces[0]["model_id"] == "orbitx-deterministic-baseline"
    assert timeout_traces[0]["termination_outcome"] == "THREAD_ABANDONED_ON_TIMEOUT"

    # Verify DB trace persistence via /orchestration/run
    db_file = tmp_path / "phase611.db"
    monkeypatch.setenv("ORBITX_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ORBITX_ENV", "test")
    get_settings.cache_clear()
    reset_engine()
    reset_application()

    api_app = create_app()
    with TestClient(api_app) as client:
        factory = get_session_factory(get_application().settings)
        with factory() as session:
            session.add(
                orm.OperatorRow(
                    operator_id="op-611",
                    username="op611",
                    password_hash=hash_password("StrongPass123!"),
                    role=OperatorRole.OPERATOR.value,
                    is_active=True,
                    created_at=utc_now_iso(),
                )
            )
            session.commit()

        tok = client.post("/auth/login", json={"username": "op611", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        hdr = {"Authorization": f"Bearer {tok}"}

        from app.ai.formation.specialists import SpecialistRunner

        orig_global = SpecialistRunner.run_task
        api_release = threading.Event()

        def _hung_api(self, *args, **kwargs):
            if kwargs["agent_def"].agent_id == "agent.orbit_analysis":
                api_release.wait(timeout=3.0)
            return orig_global(self, *args, **kwargs)

        monkeypatch.setattr(SpecialistRunner, "run_task", _hung_api)
        monkeypatch.setattr(
            "app.ai.formation.orchestrator.HardwareBudget",
            lambda *a, **kw: HardwareBudget(max_inference_time_s=0.15),
        )

        t_api = time.perf_counter()
        resp = client.post("/orchestration/run", json={"spacecraft_id": "SC-1"}, headers=hdr)
        api_elapsed = time.perf_counter() - t_api
        api_release.set()

        assert resp.status_code == 200
        assert api_elapsed < 1.5
        run_id = resp.json()["trace"]["run_id"]

        persisted = [
            t for t in client.get("/models/traces", headers=hdr).json() if t.get("orchestration_run_id") == run_id
        ]
        assert any(t.get("status") == "TIMEOUT" and t.get("termination_outcome") for t in persisted)

    reset_application()
    reset_engine()
    get_settings.cache_clear()
