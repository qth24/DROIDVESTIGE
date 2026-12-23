"""Fake recordings, used until the simulator app produces real ones.

Every scenario is a list of steps with symbolic entities. The two halves (A, B) of a pair
differ in exactly one step. Nothing here touches a device, a network or malware.

Edge rules C1-C7 come from the evaluation design. Links that the scenarios need but C1-C7 do
not cover are marked as proposals (C1 is only for a process that was forked or executed):
  X1  data read, then written into a file (L2; same token at both ends)
  X2  a file is created, then deleted (enabling; same inode)
  X3  an app is installed, then runs for the first time (enabling)
  X4  an app starts, then the same process acts with no other trigger (enabling)
  X5  a connection opens, then data arrives on it (enabling; same socket)
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from .schema import Edge, Event, Record, Recording


@dataclass(frozen=True)
class Step:
    key: str
    action: str
    subject: str
    object: str
    stage: str
    sources: tuple[str, ...]
    causes: tuple[tuple[str, str, str], ...] = ()  # (earlier step, kind, rule)


RT, SYS, FS, NET = "runtime", "syscall", "filesystem", "network"

_install = Step("install", "pkg.install", "sys:S", "app:A", "initial-access", (RT, FS))
_start = Step("start", "proc.start", "sys:S", "app:A", "execution", (SYS, RT),
              (("install", "enabling", "X3"),))
_grant = Step("grant", "perm.grant", "sys:S", "app:A", "privilege-escalation", (RT, FS))
_collect = Step("collect", "data.read", "app:A", "data:contacts", "collection", (RT, SYS),
                (("grant", "enabling", "C6"),))
_stage = Step("stage", "file.write", "app:A", "file:F", "collection", (SYS, FS),
              (("collect", "L2", "X1"),))
_reread = Step("reread", "file.read", "app:A", "file:F", "exfiltration", (SYS,),
               (("stage", "L2", "C2"),))


def _send(cause: str) -> Step:
    return Step("send", "net.send", "app:A", "host:H", "exfiltration", (NET, SYS),
                ((cause, "L2", "C7"),))


def _delete(subject: str) -> Step:
    return Step("delete", "file.delete", subject, "file:F", "defense-evasion", (SYS, FS),
                (("stage", "enabling", "X2"),))


def _p4(half: str) -> tuple[Step, ...]:
    trigger = {
        "A": Step("trigger", "net.recv", "app:A", "host:H", "command-and-control", (NET, SYS),
                  (("connect", "enabling", "X5"),)),
        "B": Step("trigger", "sched.fire", "app:A", "job:J", "execution", (RT,),
                  (("register", "enabling", "C4"),)),
    }[half]
    kind, rule = {"A": ("L2", "C5"), "B": ("enabling", "C4")}[half]
    return (
        _install, _grant, _start,
        Step("register", "sched.register", "app:A", "job:J", "persistence", (RT, FS),
             (("start", "enabling", "X4"),)),
        Step("connect", "net.connect", "app:A", "host:H", "command-and-control", (NET, SYS),
             (("start", "enabling", "X4"),)),
        trigger,
        Step("collect", "data.read", "app:A", "data:contacts", "collection", (RT, SYS),
             (("grant", "enabling", "C6"), ("trigger", kind, rule))),
        _send("collect"),
    )


def _p6(half: str) -> tuple[Step, ...]:
    return (_install, _start, _grant, _collect, _stage, _reread, _send("reread"),
            _delete({"A": "app:A", "B": "sys:S"}[half]))


def _p7(half: str) -> tuple[Step, ...]:
    send = {"A": _send("reread"),
            "B": Step("send", "sms.send", "app:A", "phone:N", "exfiltration", (RT,),
                      (("reread", "L2", "C7"),))}[half]
    return (_install, _start, _grant, _collect, _stage, _reread, send, _delete("app:A"))


def _p9(half: str) -> tuple[Step, ...]:
    origin = {"A": Step("origin", "file.read", "app:A", "file:APK", "defense-evasion", (SYS,),
                        (("start", "enabling", "X4"),)),
              "B": Step("origin", "net.recv", "app:A", "host:H", "command-and-control",
                        (NET, SYS), (("start", "enabling", "X4"),))}[half]
    return (
        _install, _start, _grant, origin,
        Step("drop", "file.write", "app:A", "file:P", "defense-evasion", (SYS, FS),
             (("origin", "L2", "X1"),)),
        Step("load", "code.load", "app:A", "file:P", "execution", (RT, SYS),
             (("drop", "L2", "C2"),)),
        _collect, _send("collect"),
    )


SCENARIOS: dict[str, tuple[Step, ...]] = {
    f"{pair}{half}": build(half)
    for pair, build in (("P4", _p4), ("P6", _p6), ("P7", _p7), ("P9", _p9))
    for half in "AB"
}
TWIN_STEP = {"P4": "trigger", "P6": "delete", "P7": "send", "P9": "origin"}


def make_recording(scenario: str, run: int, seed: int = 0) -> Recording:
    """One noisy run. Delays use one distribution for every scenario, so timing gives no hint."""
    rng = random.Random(f"{seed}/{scenario}/{run}")
    start = rng.uniform(1_000, 50_000)
    t = start + rng.uniform(1, 30)
    events, edges, records, ids = [], [], [], {}
    for i, s in enumerate(SCENARIOS[scenario], 1):
        eid = ids[s.key] = f"e{i}"
        events.append(Event(eid, t, s.action, s.subject, s.object, s.stage))
        edges += [Edge(ids[c], eid, kind, rule) for c, kind, rule in s.causes]
        for k, source in enumerate(s.sources):
            jitter = 0.0 if k == 0 else rng.uniform(0.001, 0.05)
            records.append(Record(f"{eid}-{source}", eid, source, t + jitter))
        t += rng.uniform(2, 20)
    rec = Recording(f"{scenario}-{run}", scenario[:-1], scenario, start, t,
                    tuple(events), tuple(edges), tuple(records))
    rec.validate()
    return rec


def make_dataset(runs: int = 5, seed: int = 0) -> list[Recording]:
    return [make_recording(s, r, seed) for s in SCENARIOS for r in range(runs)]
