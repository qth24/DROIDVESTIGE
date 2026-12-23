"""Models. Each one maps surviving records to a prediction and never sees the truth side.

Prediction format (shared by every present and future baseline):
  events: observed ids, plus inferred events with a time range and a confidence
  edges:  src, dst, type, confidence
  causes: for every observed event, the event right before it in the chain, "Root" or "Unknown"
"""
from __future__ import annotations

import random
from collections import Counter, defaultdict

from .schema import ObsEvent, ObsRecord, Recording, build_events

ROLES = ("v.object", "v.subject", "u.object", "u.subject")


def _timeline(events: list[ObsEvent], window: float) -> list[tuple[ObsEvent, ObsEvent | None]]:
    """Link each event to the closest earlier one that shares an entity, within the window.

    The design also has a "same app" fallback. It is not here: with one app per recording it
    would never link anything that sharing an entity does not.
    """
    out = []
    for i, v in enumerate(events):
        near = [u for u in reversed(events[:i]) if v.t - u.t <= window]
        shared = [u for u in near if {u.subject, u.object} & {v.subject, v.object}]
        out.append((v, shared[0] if shared else None))
    return out


def _empty(events: list[ObsEvent]) -> dict:
    return {
        "events": [{"id": e.id, "state": "Observed", "records": list(e.records)} for e in events],
        "edges": [],
        "causes": [],
    }


def _inferred(i: int, action: str, subject: str, obj: str,
              t_min: float | None, t_max: float | None, confidence: float) -> dict:
    return {"id": f"i{i}", "state": "Inferred", "action": action, "subject": subject,
            "object": obj, "t_min": t_min, "t_max": t_max, "confidence": confidence}


class Copy:
    """Sanity line, not a baseline: return what survived and answer Unknown everywhere."""

    def predict(self, records: list[ObsRecord]) -> dict:
        events = build_events(records)
        pred = _empty(events)
        pred["causes"] = [{"event": e.id, "answer": "Unknown", "confidence": 0.0} for e in events]
        return pred


class RandomGuess:
    """Floor for Markov: fill gaps with a random action and random surviving entities."""

    def __init__(self, seed: int = 0, rate: float = 0.3):
        self.seed, self.rate, self.actions = seed, rate, []

    def fit(self, train: list[Recording]) -> "RandomGuess":
        self.actions = sorted({e.action for rec in train for e in rec.events})
        return self

    def predict(self, records: list[ObsRecord]) -> dict:
        events = build_events(records)
        pred = Copy().predict(records)
        rng = random.Random(f"{self.seed}/{records[0].id if records else ''}")
        entities = sorted({x for e in events for x in (e.subject, e.object)})
        times = [None] + [e.t for e in events] + [None]
        for lo, hi in zip(times, times[1:]) if events else ():
            if rng.random() < self.rate:
                pred["events"].append(_inferred(
                    len(pred["events"]), rng.choice(self.actions), rng.choice(entities),
                    rng.choice(entities), lo, hi, self.rate))
        return pred


class Markov:
    """Count which event directly causes which, then fill in a missing middle event.

    For a timeline link u -> v:
      seen in training as a direct link          -> keep it
      else, some w with u -> w -> v is common    -> insert w as Inferred
      else                                       -> drop the link and answer Unknown
    """

    def __init__(self, window: float = 60.0, min_count: int = 3, min_share: float = 0.5):
        self.window, self.min_count, self.min_share = window, min_count, min_share

    def fit(self, train: list[Recording]) -> "Markov":
        kinds: dict[tuple, Counter] = defaultdict(Counter)
        middles: dict[tuple, Counter] = defaultdict(Counter)
        roles: dict[tuple, Counter] = defaultdict(Counter)
        linked, correct = Counter(), Counter()
        for rec in train:
            by_id = {e.id: e for e in rec.events}
            into = defaultdict(list)
            for edge in rec.edges:
                into[edge.dst].append(edge.src)
                kinds[by_id[edge.src].action, by_id[edge.dst].action][edge.kind] += 1
            for edge in rec.edges:
                w, v = by_id[edge.src], by_id[edge.dst]
                for uid in into[edge.src]:
                    u = by_id[uid]
                    pair = (u.action, v.action)
                    middles[pair][w.action] += 1
                    where = {"v.object": v.object, "v.subject": v.subject,
                             "u.object": u.object, "u.subject": u.subject}
                    for side in ("subject", "object"):
                        for role in ROLES:
                            if where[role] == getattr(w, side):
                                roles[pair + (w.action, side)][role] += 1
            # How often is a timeline link between these two actions a real link?
            full = [ObsEvent(e.id, e.t, e.action, e.subject, e.object, ())
                    for e in sorted(rec.events, key=lambda e: e.t)]
            for v, u in _timeline(full, self.window):
                if u is not None:
                    linked[u.action, v.action] += 1
                    correct[u.action, v.action] += u.id in into[v.id]
        self.kind = {k: c.most_common(1)[0][0] for k, c in kinds.items()}
        self.link_confidence = {k: correct[k] / linked[k] for k in self.kind if linked[k]}
        self.middle = {}
        for pair, c in middles.items():
            action, n = c.most_common(1)[0]
            share = n / c.total()
            if n >= self.min_count and share >= self.min_share:
                best = [roles[pair + (action, side)].most_common(1) for side in ("subject", "object")]
                if all(best):  # both entities can be read off u or v
                    self.middle[pair] = (action, share, best[0][0][0], best[1][0][0])
        return self

    def predict(self, records: list[ObsRecord]) -> dict:
        events = build_events(records)
        pred = _empty(events)
        previous = {v.id: u for u, v in zip(events, events[1:])}
        n = 0
        for v, u in _timeline(events, self.window):
            answer, confidence = "Unknown", 0.0
            pair = (u.action, v.action) if u else None
            if pair in self.kind:
                answer, confidence = u.id, self.link_confidence.get(pair, 0.5)
                pred["edges"].append(self._edge(u.id, v.id, self.kind[pair], confidence))
            elif pair in self.middle:
                action, confidence, subject_role, object_role = self.middle[pair]
                where = {"v.object": v.object, "v.subject": v.subject,
                         "u.object": u.object, "u.subject": u.subject}
                n += 1
                answer = f"i{n}"
                # The time range may span one gap only; the gap just before v is the guess.
                pred["events"].append(_inferred(n, action, where[subject_role],
                                                where[object_role], previous[v.id].t, v.t,
                                                confidence))
                pred["edges"] += [
                    self._edge(u.id, answer, self.kind[u.action, action], confidence),
                    self._edge(answer, v.id, self.kind[action, v.action], confidence)]
            pred["causes"].append({"event": v.id, "answer": answer, "confidence": confidence})
        return pred

    @staticmethod
    def _edge(src: str, dst: str, kind: str, confidence: float) -> dict:
        # Shared entities only show a possible flow. A confirmed one needs a token or hash match.
        return {"src": src, "dst": dst, "confidence": confidence,
                "type": "L2-possible" if kind == "L2" else "enabling"}

    def to_json(self) -> dict:
        def flat(d):
            return [[*k, v] for k, v in sorted(d.items())]
        return {"window": self.window, "kind": flat(self.kind),
                "link_confidence": flat(self.link_confidence), "middle": flat(self.middle)}

    @classmethod
    def from_json(cls, d: dict) -> "Markov":
        m = cls(window=d["window"])
        m.kind = {(a, b): v for a, b, v in d["kind"]}
        m.link_confidence = {(a, b): v for a, b, v in d["link_confidence"]}
        m.middle = {(a, b): tuple(v) for a, b, v in d["middle"]}
        return m
