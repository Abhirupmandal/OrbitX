"""Telemetry records (docs/DATA_MODEL.md §2.3)."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import Quality, TelemetrySource


class TelemetryRecord(BaseModel):
    """A single telemetry sample derived from a spacecraft state."""

    model_config = ConfigDict(extra="forbid")

    telemetry_id: str
    spacecraft_id: str
    mission_id: str | None = None
    sequence: int = Field(ge=0, default=0)
    timestamp: str = Field(description="ISO-8601 UTC timestamp.")
    source: TelemetrySource = TelemetrySource.SIMULATED
    quality: Quality = Quality.GOOD
    measurements: dict[str, float] = Field(
        default_factory=dict,
        description="Flattened numeric measurements (e.g. battery_soc, generation_w).",
    )

    @classmethod
    def from_state(
        cls,
        *,
        telemetry_id: str,
        state,  # type: ignore[no-untyped-def]  # SpacecraftState, imported lazily to avoid cycle
        sequence: int = 0,
        mission_id: str | None = None,
    ) -> "TelemetryRecord":
        """Flatten a :class:`SpacecraftState` into a telemetry record."""
        measurements = {
            "orbit_altitude_m": float(state.orbit.altitude_m),
            "orbit_phase_rad": float(state.orbit.phase_rad),
            "battery_soc": float(state.power.battery_soc),
            "battery_energy_wh": float(state.power.battery_energy_wh),
            "generation_w": float(state.power.generation_w),
            "consumption_w": float(state.power.consumption_w),
            "thermal_temperature_k": float(state.thermal.temperature_k),
            "comms_latency_s": float(state.comms.latency_s),
            "payload_images_captured": float(state.payload.images_captured),
        }
        return cls(
            telemetry_id=telemetry_id,
            spacecraft_id=state.spacecraft_id,
            mission_id=mission_id,
            sequence=sequence,
            timestamp=state.timestamp,
            source=TelemetrySource.SIMULATED,
            quality=Quality.GOOD,
            measurements=measurements,
        )
