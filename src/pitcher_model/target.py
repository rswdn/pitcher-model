"""Derive a reproducible categories-league outcome from a pitching line."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from typing import Mapping


class InvalidOutcomeError(ValueError):
    """Raised when a pitching outcome cannot be validated."""


@dataclass(frozen=True, slots=True)
class TargetRules:
    """Thresholds for the versioned categories-league target."""

    min_outs: int = 15
    max_era: float = 4.50
    max_whip: float = 1.30
    min_strikeouts: int = 5
    min_benchmarks: int = 2
    version: str = "categories_v1"

    def __post_init__(self) -> None:
        if self.min_outs < 0:
            raise ValueError("min_outs must be non-negative")
        if not isfinite(self.max_era) or self.max_era < 0:
            raise ValueError("max_era must be a finite, non-negative number")
        if not isfinite(self.max_whip) or self.max_whip < 0:
            raise ValueError("max_whip must be a finite, non-negative number")
        if self.min_strikeouts < 0:
            raise ValueError("min_strikeouts must be non-negative")
        if not 0 <= self.min_benchmarks <= 3:
            raise ValueError("min_benchmarks must be between 0 and 3")
        if not self.version.strip():
            raise ValueError("version must not be empty")


DEFAULT_RULES = TargetRules()


@dataclass(frozen=True, slots=True)
class TargetResult:
    innings_pitched: str
    era: float | None
    whip: float | None
    workload_met: bool
    era_benchmark_met: bool
    whip_benchmark_met: bool
    strikeout_benchmark_met: bool
    benchmark_count: int
    is_good_start: bool
    target_version: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _non_negative_int(name: str, value: object) -> int:
    if isinstance(value, bool):
        raise InvalidOutcomeError(f"{name} must be an integer, not a boolean")
    try:
        converted = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError) as exc:
        raise InvalidOutcomeError(f"{name} must be an integer") from exc
    if isinstance(value, float) and not value.is_integer():
        raise InvalidOutcomeError(f"{name} must be an integer")
    if isinstance(value, str) and value.strip() != str(converted):
        raise InvalidOutcomeError(f"{name} must be an integer")
    if converted < 0:
        raise InvalidOutcomeError(f"{name} must be non-negative")
    return converted


def innings_to_outs(value: object) -> int:
    """Convert baseball innings notation (for example ``5.2``) to outs."""

    text = str(value).strip()
    whole, separator, remainder = text.partition(".")
    if not whole.isdigit() or (separator and remainder not in {"0", "1", "2"}):
        raise InvalidOutcomeError(f"invalid baseball innings value: {value!r}")
    innings = int(whole)
    partial_outs = int(remainder) if separator else 0
    return innings * 3 + partial_outs


def outs_to_innings(outs: object) -> str:
    validated = _non_negative_int("outs_recorded", outs)
    return f"{validated // 3}.{validated % 3}"


def derive_target(
    outcome: Mapping[str, object], rules: TargetRules = DEFAULT_RULES
) -> TargetResult:
    """Validate raw outcome fields and derive the versioned target."""

    required = ("outs_recorded", "hits_allowed", "earned_runs", "walks", "strikeouts")
    missing = [name for name in required if name not in outcome]
    if missing:
        raise InvalidOutcomeError(f"missing outcome fields: {', '.join(missing)}")

    outs = _non_negative_int("outs_recorded", outcome["outs_recorded"])
    hits = _non_negative_int("hits_allowed", outcome["hits_allowed"])
    earned_runs = _non_negative_int("earned_runs", outcome["earned_runs"])
    walks = _non_negative_int("walks", outcome["walks"])
    strikeouts = _non_negative_int("strikeouts", outcome["strikeouts"])

    era = earned_runs * 27 / outs if outs else None
    whip = (hits + walks) * 3 / outs if outs else None
    era_met = era is not None and era <= rules.max_era
    whip_met = whip is not None and whip <= rules.max_whip
    strikeouts_met = strikeouts >= rules.min_strikeouts
    benchmark_count = sum((era_met, whip_met, strikeouts_met))
    workload_met = outs >= rules.min_outs

    return TargetResult(
        innings_pitched=outs_to_innings(outs),
        era=round(era, 3) if era is not None else None,
        whip=round(whip, 3) if whip is not None else None,
        workload_met=workload_met,
        era_benchmark_met=era_met,
        whip_benchmark_met=whip_met,
        strikeout_benchmark_met=strikeouts_met,
        benchmark_count=benchmark_count,
        is_good_start=workload_met and benchmark_count >= rules.min_benchmarks,
        target_version=rules.version,
    )
