"""The worked example from the evaluation design: 7 events, 6 L2 edges, e3 and e5 hidden."""
import pytest

from droidvestige.masking import Masked, observe
from droidvestige.schema import Edge, Event, Record, Recording, build_events
from droidvestige.scoring import max_matching, score, summarise

ACTIONS = ["proc.start", "data.read", "file.write", "file.read", "net.connect", "net.send",
           "net.recv"]
REC = Recording(
    "hand", "hand", "handA", 0.0, 80.0,
    tuple(Event(f"e{i}", i * 10.0, a, "app:A", "file:F", f"s{i}")
          for i, a in enumerate(ACTIONS, 1)),
    tuple(Edge(f"e{a}", f"e{b}", "L2", "C2")
          for a, b in [(1, 2), (1, 3), (3, 4), (4, 5), (5, 6), (6, 7)]),
    tuple(Record(f"r{i}", f"e{i}", "syscall", i * 10.0) for i in range(1, 8)))
OBS = observe(REC, Masked("hand", "M1", None, "", frozenset({"r1", "r2", "r4", "r6", "r7"})))
O = {OBS.event_of_record[e.records[0]]: e for e in build_events(OBS.records)}


def inferred(i, like, action=None, lo=None, hi=None, conf=1.0):
    e = next(e for e in REC.events if e.id == like)
    return {"id": i, "state": "Inferred", "action": action or e.action,
            "subject": OBS.entity_to_obs[e.subject], "object": OBS.entity_to_obs[e.object],
            "t_min": lo, "t_max": hi, "confidence": conf}


def run(extra=(), edges=()):
    ids = {**{k: e.id for k, e in O.items()}, "X": "X", "I3": "I3"}
    pred = {"events": [{"id": e.id, "state": "Observed"} for e in O.values()] + list(extra),
            "edges": [{"src": ids[a], "dst": ids[b], "type": "L2-possible", "confidence": 1}
                      for a, b in edges], "causes": []}
    return summarise(score(REC, OBS, pred))


GOOD3 = inferred("I3", "e3", lo=20, hi=40)
BAD5 = inferred("X", "e5", action="sms.send", lo=40, hi=60)
OBSERVED_EDGES = [("e1", "e2"), ("e6", "e7")]


@pytest.mark.parametrize("extra, edges, f1, err, her, edge", [
    ([], [], 0.833, 0, None, 0),
    ([GOOD3, BAD5], [("e1", "I3"), ("I3", "e4"), ("e4", "X"), ("X", "e6")], 0.857, .5, .5, .5),
    ([GOOD3], [("e1", "I3"), ("I3", "e4")], 0.923, .5, 0, 0.667),
])
def test_hand_example(extra, edges, f1, err, her, edge):
    s = run(extra, OBSERVED_EDGES + edges)
    assert s["All_event_F1"] == pytest.approx(f1, abs=5e-4)
    assert s["ERR_h"] == err
    assert s["HER"] == her
    assert s["Edge_F1_h_L2"] == pytest.approx(edge, abs=5e-4)


def test_duplicate_guess_counts_as_hallucination():
    s = run([GOOD3, {**GOOD3, "id": "X"}])
    assert (s["HER"], s["ERR_h"]) == (0.5, 0.5)


def test_time_range_wider_than_one_gap_earns_nothing():
    assert run([{**GOOD3, "t_min": 0, "t_max": 80}])["HER"] == 1


def test_wrong_entity_only_counts_as_loose_match():
    s = run([{**GOOD3, "object": "file:99"}])
    assert (s["ERR_h"], s["ERR_h_loose"]) == (0, 0.5)


def test_matching_is_maximum_not_greedy():
    assert len(max_matching({"a": ["x", "y"], "b": ["x"]})) == 2


def test_reusing_an_observed_id_is_rejected():
    with pytest.raises(ValueError):
        run([{**GOOD3, "id": O["e1"].id}])
