import json

import pytest

from droidvestige import cli
from droidvestige.baselines import Copy, Markov
from droidvestige.masking import Masked, observe
from droidvestige.scoring import score, summarise
from droidvestige.synthetic import make_dataset, make_recording


def test_markov_fills_the_gap_it_learned():
    """P7 held out: file.write -> file.read -> net.send was learned from P6."""
    model = Markov().fit([r for r in make_dataset(3) if r.pair != "P7"])
    rec = make_recording("P7A", 0)
    kept = frozenset(r.id for r in rec.records if r.event != "e6")  # hide file.read
    o = observe(rec, Masked(rec.id, "x", None, "", kept))
    pred = model.predict(o.records)
    guess = [e for e in pred["events"] if e["state"] == "Inferred"]
    s = summarise(score(rec, o, pred))
    assert [g["action"] for g in guess] == ["file.read"]
    assert (s["HER"], s["ERR_h"]) == (0, 1)


def test_model_survives_saving():
    model = Markov().fit(make_dataset(2))
    again = Markov.from_json(json.loads(json.dumps(model.to_json())))
    rec = make_recording("P6A", 5)
    records = observe(rec, Masked(rec.id, "x", None, "", frozenset(
        r.id for r in rec.records if r.event != "e6"))).records
    assert again.predict(records) == model.predict(records)


@pytest.mark.parametrize("model", [Copy(), Markov().fit(make_dataset(1))])
def test_empty_evidence_gives_an_empty_answer(model):
    assert model.predict([]) == {"events": [], "edges": [], "causes": []}


def test_commands_match_demo_and_predict_never_needs_truth(tmp_path):
    truth, obs, pred = tmp_path / "truth", tmp_path / "obs", tmp_path / "pred"
    model = tmp_path / "model.json"
    run = lambda *a: cli.main([str(x) for x in a])
    run("generate", "--truth", truth, "--runs", 1)
    run("mask", "--truth", truth, "--obs", obs, "--seeds", 1)
    run("fit", "--truth", truth, "--model", model, "--leave-out", "P7")
    hidden_away = truth.rename(tmp_path / "elsewhere")
    run("predict", "--obs", obs, "--model", model, "--out", pred)
    hidden_away.rename(truth)
    parts = cli.score_all(truth, obs, pred)
    cli.demo(tmp_path / "demo", runs=1, seeds=1, seed=0)
    whole = cli.score_all(tmp_path / "demo/truth", tmp_path / "demo/obs",
                          tmp_path / "demo/pred/markov")
    p7 = {k: v for k, v in parts.items() if k[1] == "P7"}
    assert p7 and p7 == {k: v for k, v in whole.items() if k[1] == "P7"}
