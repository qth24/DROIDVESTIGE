"""Data model shared by every step.

Truth side (never given to a model): Recording, with events, edges and records.
Model side: a list of ObsRecord, which carries no stage, scenario or truth id.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

ACTIONS = frozenset(
    "pkg.install pkg.update perm.grant access.enable proc.start proc.exec "
    "file.write file.read file.delete code.load ipc.call bcast.recv "
    "sched.register sched.fire net.connect net.send net.recv data.read "
    "ui.overlay sms.send log.clear".split()
)
SOURCES = ("network", "syscall", "filesystem", "runtime")
MERGE_SECONDS = 60.0  # same action, subject and object closer than this is one event


@dataclass(frozen=True)
class Event:
    id: str
    t: float  # start, in seconds of boot clock
    action: str
    subject: str
    object: str
    stage: str  # evaluator only


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    kind: str  # "L2" (data flow) or "enabling"
    rule: str


@dataclass(frozen=True)
class Record:
    id: str
    event: str  # truth event that this record proves
    source: str
    t: float


@dataclass(frozen=True)
class Recording:
    id: str
    pair: str
    scenario: str
    start: float
    end: float
    events: tuple[Event, ...]
    edges: tuple[Edge, ...]
    records: tuple[Record, ...]

    def validate(self) -> None:
        by_id = {e.id: e for e in self.events}
        if len(by_id) != len(self.events):
            raise ValueError(f"{self.id}: duplicate event id")
        for e in self.events:
            if e.action not in ACTIONS:
                raise ValueError(f"{self.id}: unknown action {e.action}")
            if not self.start <= e.t <= self.end:
                raise ValueError(f"{self.id}: event {e.id} outside the recording")
        for edge in self.edges:
            if by_id[edge.src].t >= by_id[edge.dst].t:
                raise ValueError(f"{self.id}: edge {edge.src}->{edge.dst} goes back in time")
        proved = {r.event for r in self.records}
        if proved != set(by_id):
            raise ValueError(f"{self.id}: every event needs a record, and every record an event")
        if any(r.source not in SOURCES for r in self.records):
            raise ValueError(f"{self.id}: unknown source")
        last: dict[tuple, float] = {}
        for e in sorted(self.events, key=lambda e: e.t):
            key = (e.action, e.subject, e.object)
            if key in last and e.t - last[key] < MERGE_SECONDS:
                raise ValueError(f"{self.id}: {key} repeats within {MERGE_SECONDS:.0f} s; merge it")
            last[key] = e.t

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "Recording":
        return cls(**{**d,
                      "events": tuple(Event(**x) for x in d["events"]),
                      "edges": tuple(Edge(**x) for x in d["edges"]),
                      "records": tuple(Record(**x) for x in d["records"])})


@dataclass(frozen=True)
class ObsRecord:
    """One surviving log line, as a model sees it."""
    id: str
    source: str
    t: float
    action: str
    subject: str
    object: str


@dataclass(frozen=True)
class ObsEvent:
    id: str
    t: float
    action: str
    subject: str
    object: str
    records: tuple[str, ...]


def build_events(records: list[ObsRecord]) -> list[ObsEvent]:
    """Merge surviving records into observed events. Uses nothing but the records."""
    groups: list[list[ObsRecord]] = []
    open_group: dict[tuple, list[ObsRecord]] = {}
    for r in sorted(records, key=lambda r: (r.t, r.id)):
        key = (r.action, r.subject, r.object)
        g = open_group.get(key)
        if g is None or r.t - g[-1].t >= MERGE_SECONDS:
            g = open_group[key] = []
            groups.append(g)
        g.append(r)
    return [ObsEvent(f"o{i}", g[0].t, g[0].action, g[0].subject, g[0].object,
                     tuple(r.id for r in g))
            for i, g in enumerate(groups, 1)]
