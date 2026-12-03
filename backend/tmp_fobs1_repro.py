"""F-OBS-1 reproduction harness (temporary; deleted after the fix).

Generates four physical anomalies through the live IntelligenceService, persists
them, and reports whether anomaly identity is unique/valid or a stringified
callable. Prints machine-readable lines so BEFORE and AFTER can be diffed.

Run from ``backend/``:  py -3.12 tmp_fobs1_repro.py
"""
from __future__ import annotations

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.domain.enums import TelemetryQuality
from app.domain.telemetry import TelemetryRecord
from app.intelligence.service import IntelligenceConfig, IntelligenceService
from app.platform import orm
from app.platform.ids import new_ulid

TS = "2026-01-01T00:00:00.000Z"


def _record(seq: int, soc: float) -> TelemetryRecord:
    return TelemetryRecord(
        telemetry_id=new_ulid(),
        spacecraft_id="SC-1",
        sequence=seq,
        timestamp=TS,
        measurements={"battery_soc": soc, "generation_w": 120.0},
    )


def main() -> int:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    orm.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()

    # Four consecutive under-voltage samples => four physical anomalies in memory.
    stream = [(_record(i, 0.10), float(i), TelemetryQuality.VALID) for i in range(4)]

    service = IntelligenceService(
        config=IntelligenceConfig(baseline_mode="static"),
        session=session,
        persist=True,
    )
    service.run(stream, spacecraft_id="SC-1", scenario="fobs1-repro")
    session.commit()

    in_memory = service.anomalies
    ids = [a.anomaly_id for a in in_memory]
    rows = session.execute(select(orm.AnomalyRow)).scalars().all()
    persisted_ids = [r.anomaly_id for r in rows]

    print(f"N_ANOMALIES_IN_MEMORY={len(in_memory)}")
    print(f"UNIQUE_ANOMALY_IDS={len(set(ids))}")
    print(f"FUNCTION_REPR_PRESENT={any('<function' in i for i in ids)}")
    print(f"N_ANOMALY_ROWS_PERSISTED={len(rows)}")
    print(f"PERSISTENCE_COLLAPSED={len(in_memory) > 1 and len(rows) == 1}")
    print(f"IDS_EQUAL_IN_MEMORY_AND_DB={set(ids) == set(persisted_ids)}")
    print(f"SAMPLE_ANOMALY_ID={ids[0] if ids else None!r}")

    ok = (
        len(in_memory) == 4
        and len(set(ids)) == 4
        and not any("<function" in i for i in ids)
        and len(rows) == 4
    )
    print(f"RESULT={'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
