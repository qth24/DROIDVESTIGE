from dataclasses import asdict, replace

import pytest

from droidvestige.masking import LEVELS, Masked, all_masks, m4_time_cut, observe
from droidvestige.schema import Recording, build_events
from droidvestige.scoring import determinable
from droidvestige.synthetic import SCENARIOS, TWIN_STEP, make_dataset, make_recording

RECS = make_dataset(runs=2)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_masks_are_reproducible_and_bounded(scenario):
    rec = make_recording(scenario, 0)
    masks = all_masks(rec)
    assert masks == all_masks(rec)
    assert len(masks) <= 99
    assert sum(m.pattern == "M2" for m in masks) == 14
    for m in masks:
        if m.pattern in ("M1", "M3", "M4"):
            assert m.retained(rec) <= m.target


def test_m1_stops_as_soon_as_target_is_met():
    rec = RECS[0]
    for m in all_masks(rec):
        if m.pattern == "M1":
            assert m.retained(rec) > m.target - 1 / len(rec.events) - 1e-9


def test_m4_keeps_only_the_newest_records():
    rec = RECS[0]
    for level in LEVELS:
        kept = m4_time_cut(rec, level)
        gone = [r.t for r in rec.records if r.id not in kept]
        assert max(gone) <= min(r.t for r in rec.records if r.id in kept)


def test_event_is_hidden_only_when_every_record_is_gone():
    rec = RECS[0]
    e1 = [r.id for r in rec.records if r.event == "e1"]
    one_left = frozenset(r.id for r in rec.records) - {e1[0]}
    assert "e1" in Masked(rec.id, "M1", None, "", one_left).visible(rec)
    assert "e1" not in Masked(rec.id, "M1", None, "", one_left - set(e1)).visible(rec)


def test_observation_carries_no_truth():
    for rec in RECS:
        for m in all_masks(rec, seeds=2):
            o = observe(rec, m)
            text = " ".join(str(asdict(r)) for r in o.records)
            assert all(set(asdict(r)) == {"id", "source", "t", "action", "subject", "object"}
                       for r in o.records)
            assert "MISSING" not in text.upper()
            assert not any(s.stage in text for s in rec.events)
            # entity numbers restart at 1 with no jump that would reveal a hidden entity
            numbers = {}
            for r in o.records:
                for x in (r.subject, r.object):
                    kind, n = x.split(":")
                    numbers.setdefault(kind, set()).add(int(n))
            assert all(v == set(range(1, len(v) + 1)) for v in numbers.values())


def test_hidden_content_cannot_change_the_observation():
    """Rewrite every hidden event; what the model sees must stay byte for byte the same."""
    for rec in RECS:
        for m in all_masks(rec, seeds=2):
            seen = m.visible(rec)
            changed = replace(rec, events=tuple(
                e if e.id in seen else replace(e, action="ui.overlay", object="host:other")
                for e in rec.events))
            assert observe(rec, m).records == observe(changed, m).records


@pytest.mark.parametrize("pair", TWIN_STEP)
def test_twins_look_the_same_without_the_step_that_differs(pair):
    def view(half):
        rec = make_recording(pair + half, 0)
        step = next(f"e{i}" for i, s in enumerate(SCENARIOS[pair + half], 1)
                    if s.key == TWIN_STEP[pair])
        kept = frozenset(r.id for r in rec.records if r.event != step)
        events = build_events(observe(rec, Masked(rec.id, "x", None, "", kept)).records)
        return [(e.action, e.subject, e.object) for e in events], determinable(events)

    (a, known_a), (b, known_b) = view("A"), view("B")
    assert a == b
    assert known_a == known_b


def test_unknown_is_right_when_twins_disagree_on_the_cause():
    # P9 without its origin: the dropped file came from the APK or from the network.
    rec = make_recording("P9A", 0)
    kept = frozenset(r.id for r in rec.records if r.event != "e4")
    events = build_events(observe(rec, Masked(rec.id, "x", None, "", kept)).records)
    known = {e.action: determinable(events)[e.id] for e in events}
    assert known["file.write"] is False
    assert known["code.load"] is True


def test_everything_is_determinable_with_full_evidence():
    for rec in RECS:
        o = observe(rec, all_masks(rec, seeds=1)[0])
        assert all(determinable(build_events(o.records)).values())


def test_recording_round_trips_and_validates():
    for rec in RECS:
        again = Recording.from_json(rec.to_json())
        assert again == rec
        again.validate()
    with pytest.raises(ValueError):
        replace(RECS[0], records=RECS[0].records[4:]).validate()


@pytest.mark.xfail(strict=True, reason="all scenarios have 8 events, so 8 - visible = hidden; "
                   "vary the chain length before training any learned model")
def test_chain_length_does_not_reveal_how_much_is_hidden():
    assert len({len(steps) for steps in SCENARIOS.values()}) > 1


def test_app_start_is_a_cause_only_when_nothing_else_triggered_the_action():
    for steps in SCENARIOS.values():
        start = next(s for s in steps if s.action == "proc.start")
        for s in steps:
            if any(rule == "X4" for _, _, rule in s.causes):
                assert s.causes == (("start", "enabling", "X4"),)
                assert s.subject == start.object
