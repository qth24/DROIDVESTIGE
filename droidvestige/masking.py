"""Remove evidence in a controlled way (M1-M4) and write what a model may see.

A mask removes records, not events. An event is hidden only when all its records are gone.
After removal, record ids and entity names are issued again, so neither a jump in numbering
nor a placeholder tells the model how much is missing or where.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from itertools import combinations

from .schema import SOURCES, ObsRecord, Recording

LEVELS = (0.8, 0.6, 0.4, 0.2)


@dataclass(frozen=True)
class Masked:
    """Evaluator-side description of one masked version."""
    recording: str
    pattern: str        # full, M1, M2, M3 or M4
    target: float | None  # wanted share of visible events; None for M2
    detail: str         # seed or removed sources
    kept: frozenset[str]

    def visible(self, rec: Recording) -> set[str]:
        return {r.event for r in rec.records if r.id in self.kept}

    def retained(self, rec: Recording) -> float:
        return len(self.visible(rec)) / len(rec.events)


def _remove_until(rec: Recording, units: list[list[str]], target: float) -> frozenset[str]:
    event_of = {r.id: r.event for r in rec.records}
    kept = set(event_of)
    for unit in units:
        if len({event_of[r] for r in kept}) / len(rec.events) <= target:
            break
        kept -= set(unit)
    return frozenset(kept)


def m1_random(rec: Recording, target: float, seed: int) -> frozenset[str]:
    ids = [r.id for r in rec.records]
    random.Random(f"M1/{rec.id}/{seed}").shuffle(ids)
    return _remove_until(rec, [[i] for i in ids], target)


def m2_sources(rec: Recording, removed: tuple[str, ...]) -> frozenset[str]:
    return frozenset(r.id for r in rec.records if r.source not in removed)


def m3_stage(rec: Recording, target: float, seed: int) -> frozenset[str]:
    stage_of = {e.id: e.stage for e in rec.events}
    stages = sorted(set(stage_of.values()))
    random.Random(f"M3/{rec.id}/{seed}").shuffle(stages)
    units = [[r.id for r in rec.records if stage_of[r.event] == s] for s in stages]
    return _remove_until(rec, units, target)


def m4_time_cut(rec: Recording, target: float) -> frozenset[str]:
    """Drop the oldest records first, like a buffer that was overwritten."""
    oldest = sorted(rec.records, key=lambda r: (r.t, r.id))
    return _remove_until(rec, [[r.id] for r in oldest], target)


def all_masks(rec: Recording, seeds: int = 10) -> list[Masked]:
    """At most 1 + 40 + 14 + 40 + 4 = 99 versions; repeats within a condition are dropped."""
    out = [Masked(rec.id, "full", 1.0, "", frozenset(r.id for r in rec.records))]
    for level in LEVELS:
        for s in range(seeds):
            out.append(Masked(rec.id, "M1", level, f"seed{s}", m1_random(rec, level, s)))
            out.append(Masked(rec.id, "M3", level, f"seed{s}", m3_stage(rec, level, s)))
        out.append(Masked(rec.id, "M4", level, "", m4_time_cut(rec, level)))
    for n in (1, 2, 3):
        for gone in combinations(SOURCES, n):
            out.append(Masked(rec.id, "M2", None, "-" + ",".join(gone), m2_sources(rec, gone)))
    seen, unique = set(), []
    for m in out:
        condition = m.detail if m.pattern == "M2" else m.target
        key = (m.pattern, condition, m.kept)
        if key not in seen:
            seen.add(key)
            unique.append(m)
    return unique


@dataclass(frozen=True)
class Observation:
    """Model input, plus the two maps that only the evaluator may use."""
    records: list[ObsRecord]
    event_of_record: dict[str, str]   # new record id -> truth event id
    entity_to_obs: dict[str, str]     # truth entity -> name in the observation


def observe(rec: Recording, mask: Masked, salt: str = "") -> Observation:
    rng = random.Random(f"obs/{salt}/{rec.id}/{mask.pattern}/{mask.target}/{mask.detail}")
    events = {e.id: e for e in rec.events}
    kept = sorted((r for r in rec.records if r.id in mask.kept), key=lambda r: (r.t, r.id))
    names: dict[str, str] = {}
    counts: dict[str, int] = {}

    def rename(entity: str) -> str:
        if entity not in names:
            kind = entity.split(":", 1)[0]
            counts[kind] = counts.get(kind, 0) + 1
            names[entity] = f"{kind}:{counts[kind]}"
        return names[entity]

    records, back = [], {}
    for r in kept:
        e = events[r.event]
        new_id = f"{rng.getrandbits(64):016x}"
        back[new_id] = r.event
        records.append(ObsRecord(new_id, r.source, round(r.t, 6), e.action,
                                 rename(e.subject), rename(e.object)))
    return Observation(records, back, names)
