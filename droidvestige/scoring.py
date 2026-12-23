"""Score a prediction against what was hidden. Copying what survived earns nothing here.

Counts are summed over many masked versions before any division. When a denominator is 0 the
metric is None, never 0 or 1.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from .masking import Observation
from .schema import ObsEvent, Recording, build_events
from .synthetic import SCENARIOS


def max_matching(options: dict[str, list[str]]) -> dict[str, str]:
    """Largest one-to-one matching (augmenting paths)."""
    owner: dict[str, str] = {}

    def place(left: str, seen: set[str]) -> bool:
        for right in options[left]:
            if right not in seen:
                seen.add(right)
                if right not in owner or place(owner[right], seen):
                    owner[right] = left
                    return True
        return False

    for left in options:
        place(left, set())
    return {left: right for right, left in owner.items()}


# --- What does the surviving evidence determine? -------------------------------------------

def _explanations(events: list[ObsEvent], steps) -> list[tuple[int, ...]]:
    """Every way to place the observed events, in order, on the steps of one scenario."""
    found = []

    def go(i: int, first: int, to_obs: dict[str, str], used: dict[str, str], path: tuple):
        if i == len(events):
            found.append(path)
            return
        e = events[i]
        for k in range(first, len(steps)):
            s = steps[k]
            if s.action != e.action:
                continue
            a, b = dict(to_obs), dict(used)
            if all(sym.split(":")[0] == name.split(":")[0]
                   and a.setdefault(sym, name) == name and b.setdefault(name, sym) == sym
                   for sym, name in ((s.subject, e.subject), (s.object, e.object))):
                go(i + 1, k + 1, a, b, path + (k,))

    go(0, 0, {}, {}, ())
    return found


def determinable(events: list[ObsEvent], library=None) -> dict[str, bool]:
    """Is the cause of each observed event the same in every scenario that fits the evidence?

    Depends on the scenario library, so it only means something for scripted scenarios.
    """
    answers: dict[str, list[frozenset]] = defaultdict(list)
    for steps in (library or SCENARIOS).values():
        index = {s.key: k for k, s in enumerate(steps)}
        for path in _explanations(events, steps):
            at = {k: e.id for k, e in zip(path, events)}
            for k, e in zip(path, events):
                causes = [index[c] for c, _, _ in steps[k].causes]
                answers[e.id].append(frozenset(
                    at.get(c, ("hidden", steps[c].action)) for c in causes) or frozenset({"Root"}))
    # One true cause is enough, so a question is answerable if some answer is right everywhere.
    return {e.id: bool(answers[e.id]) and bool(frozenset.intersection(*answers[e.id]))
            for e in events}


# --- Scoring --------------------------------------------------------------------------------

def score(rec: Recording, obs: Observation, pred: dict, library=None) -> Counter:
    c: Counter = Counter()
    truth = {e.id: e for e in rec.events}
    events = build_events(obs.records)  # rebuilt here: a prediction cannot redefine what survived
    true_id = {e.id: obs.event_of_record[e.records[0]] for e in events}
    hidden = {i: e for i, e in truth.items() if i not in set(true_id.values())}
    name = obs.entity_to_obs
    inferred = {p["id"]: p for p in pred["events"] if p["state"] == "Inferred"}
    if set(inferred) & set(true_id) or len(inferred) != sum(
            p["state"] == "Inferred" for p in pred["events"]):
        raise ValueError("inferred ids must be unique and differ from observed ids")

    # An inferred event must sit inside one gap between neighbouring observed events.
    bounds = [rec.start] + [e.t for e in events] + [rec.end]
    gaps = list(zip(bounds, bounds[1:]))

    def in_time(p: dict, t: float) -> bool:
        lo = rec.start if p["t_min"] is None else p["t_min"]
        hi = rec.end if p["t_max"] is None else p["t_max"]
        return lo <= t <= hi and any(a <= lo and hi <= b for a, b in gaps)

    def options(strict: bool) -> dict[str, list[str]]:
        return {pid: [i for i, e in hidden.items()
                      if p["action"] == e.action and in_time(p, e.t)
                      and (not strict or (p["subject"], p["object"])
                           == (name.get(e.subject), name.get(e.object)))]
                for pid, p in inferred.items()}

    match = max_matching(options(strict=True))
    c["versions"] += 1
    c["hidden"] += len(hidden)
    c["reachable"] += sum(e.subject in name and e.object in name for e in hidden.values())
    c["inferred"] += len(inferred)
    c["matched"] += len(match)
    c["matched_loose"] += len(max_matching(options(strict=False)))
    c["silent_versions"] += bool(hidden) and not inferred
    c["events_true"] += len(truth)
    c["events_pred"] += len(events) + len(inferred)
    c["events_correct"] += len(events) + len(match)
    for pid, p in inferred.items():
        c["brier_sum"] += (p["confidence"] - (pid in match)) ** 2

    # Edges. An inferred event that matched nothing keeps its own id, so its edges are wrong.
    where = {**true_id, **match}
    guessed = {(where.get(e["src"], e["src"]), where.get(e["dst"], e["dst"])):
               e["type"].split("-")[0] for e in pred["edges"]}
    real = {(e.src, e.dst): e.kind for e in rec.edges}
    seen = set(true_id.values())
    for kind in ("L2", "enabling"):
        g = {e for e, k in guessed.items() if k == kind and not set(e) <= seen}
        r = {e for e, k in real.items() if k == kind and not set(e) <= seen}
        c[f"{kind}_pred"] += len(g)
        c[f"{kind}_true"] += len(r)
        c[f"{kind}_correct"] += len(g & r)
    c["chain_pred"] += len(guessed)
    c["chain_true"] += len(real)
    c["chain_correct"] += sum(real.get(e) == k for e, k in guessed.items())

    # Causes and Unknown.
    causes = defaultdict(set)
    for e in rec.edges:
        causes[e.dst].add(e.src)
    answers = {a["event"]: a["answer"] for a in pred["causes"]}
    known = determinable(events, library)
    for e in events:
        a = answers.get(e.id, "Unknown")
        c["questions"] += 1
        c["undeterminable"] += not known[e.id]
        if a == "Unknown":
            c["unknown"] += 1
            c["unknown_right"] += not known[e.id]
        else:
            right = causes[true_id[e.id]] or {"Root"}
            c["answered"] += 1
            c["answered_right"] += where.get(a, a) in right

    # Stages that lost every event.
    gone = {e.stage for e in truth.values()} - {truth[i].stage for i in seen}
    c["stages_gone"] += len(gone)
    c["stages_recovered"] += len(gone & {hidden[i].stage for i in match.values()})
    return c


def _ratio(a: float, b: float) -> float | None:
    return a / b if b else None


def _f1(correct: int, predicted: int, true: int) -> float | None:
    return _ratio(2 * correct, predicted + true)


def summarise(c: Counter) -> dict[str, float | None]:
    determined = c["questions"] - c["undeterminable"]
    return {
        "retained": _ratio(c["events_true"] - c["hidden"], c["events_true"]),
        "HER": _ratio(c["inferred"] - c["matched"], c["inferred"]),
        "ERR_h": _ratio(c["matched"], c["hidden"]),
        "ERR_h_ceiling": _ratio(c["reachable"], c["hidden"]),
        "ERR_h_loose": _ratio(c["matched_loose"], c["hidden"]),
        "Edge_F1_h_L2": _f1(c["L2_correct"], c["L2_pred"], c["L2_true"]),
        "Edge_F1_h_enabling": _f1(c["enabling_correct"], c["enabling_pred"], c["enabling_true"]),
        "Chain_F1": _f1(c["chain_correct"], c["chain_pred"], c["chain_true"]),
        "All_event_F1": _f1(c["events_correct"], c["events_pred"], c["events_true"]),
        "Cause_accuracy": _ratio(c["answered_right"], c["answered"]),
        "Cause_coverage": _ratio(c["answered"], c["questions"]),
        "Unknown_precision": _ratio(c["unknown_right"], c["unknown"]),
        "Unknown_recall": _ratio(c["unknown_right"], c["undeterminable"]),
        "Over_abstention": _ratio(c["unknown"] - c["unknown_right"], determined),
        "Stage_completion": _ratio(c["stages_recovered"], c["stages_gone"]),
        "Brier": _ratio(c["brier_sum"], c["inferred"]),
    }
