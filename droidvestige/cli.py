"""Command line: generate -> mask -> fit -> predict -> score, or `demo` for all of it.

`fit` reads truth of the training pairs only. `predict` gets an obs/ folder and a model file,
and no path to truth/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from .baselines import Copy, Markov, RandomGuess
from .masking import Observation, all_masks, observe
from .schema import ObsRecord, Recording
from .scoring import score, summarise
from .synthetic import make_dataset

COLUMNS = ("retained", "HER", "ERR_h", "ERR_h_ceiling", "Edge_F1_h_L2", "Cause_accuracy",
           "Cause_coverage", "Unknown_recall", "Over_abstention")


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_truth(truth: Path) -> list[Recording]:
    return [Recording.from_json(_read(p)) for p in sorted((truth / "recordings").glob("*.json"))]


def load_obs(path: Path) -> list[ObsRecord]:
    return [ObsRecord(**json.loads(x)) for x in path.read_text(encoding="utf-8").splitlines()]


def generate(truth: Path, runs: int, seed: int) -> None:
    for rec in make_dataset(runs, seed):
        _write(truth / "recordings" / f"{rec.id}.json", rec.to_json())


def mask(truth: Path, obs: Path, seeds: int) -> None:
    """obs/ file names are hashes, so they do not reveal the scenario or the mask."""
    obs.mkdir(parents=True, exist_ok=True)
    index = {}
    for rec in load_truth(truth):
        for m in all_masks(rec, seeds):
            o = observe(rec, m)
            name = hashlib.sha256(
                f"{rec.id}/{m.pattern}/{m.target}/{m.detail}".encode()).hexdigest()[:16]
            lines = (json.dumps(asdict(r)) for r in o.records)
            (obs / f"{name}.jsonl").write_text("\n".join(lines), encoding="utf-8")
            index[name] = {"recording": rec.id, "pattern": m.pattern, "target": m.target,
                           "detail": m.detail, "kept": sorted(m.kept),
                           "event_of_record": o.event_of_record, "entity_to_obs": o.entity_to_obs}
    _write(truth / "masks.json", index)


def predict(obs: Path, model, out: Path, names: list[str] | None = None) -> None:
    for name in names if names is not None else sorted(p.stem for p in obs.glob("*.jsonl")):
        _write(out / f"{name}.json", model.predict(load_obs(obs / f"{name}.jsonl")))


def score_all(truth: Path, obs: Path, pred: Path) -> dict[tuple[str, str], Counter]:
    """Counters by (pattern, recording pair)."""
    recs = {r.id: r for r in load_truth(truth)}
    out: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for name, m in _read(truth / "masks.json").items():
        path = pred / f"{name}.json"
        if path.exists():
            o = Observation(load_obs(obs / f"{name}.jsonl"), m["event_of_record"],
                            m["entity_to_obs"])
            rec = recs[m["recording"]]
            out[m["pattern"], rec.pair] += score(rec, o, _read(path))
    return out


def table(counters: dict[tuple[str, str], Counter], by: int = 0) -> str:
    """Markdown table by mask pattern (by=0) or by scenario pair (by=1)."""
    rows = defaultdict(Counter)
    for key, c in counters.items():
        rows[key[by]] += c
    lines = ["| | " + " | ".join(COLUMNS) + " |", "|---" * (len(COLUMNS) + 1) + "|"]
    for name in sorted(rows):
        s = summarise(rows[name])
        lines.append(f"| {name} | " + " | ".join(
            "-" if s[k] is None else f"{s[k]:.3f}" for k in COLUMNS) + " |")
    return "\n".join(lines)


def demo(out: Path, runs: int, seeds: int, seed: int) -> str:
    """Leave one pair out: train on the other pairs, predict and score the one left out."""
    truth, obs = out / "truth", out / "obs"
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty; choose a new folder")
    generate(truth, runs, seed)
    mask(truth, obs, seeds)
    recs = load_truth(truth)
    index = _read(truth / "masks.json")
    pair_of = {r.id: r.pair for r in recs}
    models = {"copy": lambda tr: Copy(), "random": lambda tr: RandomGuess(seed).fit(tr),
              "markov": lambda tr: Markov().fit(tr)}
    text = []
    for label, make in models.items():
        for held_out in sorted(set(pair_of.values())):
            model = make([r for r in recs if r.pair != held_out])
            names = [n for n, m in index.items() if pair_of[m["recording"]] == held_out]
            predict(obs, model, out / "pred" / label, names)
        counters = score_all(truth, obs, out / "pred" / label)
        text.append(f"## {label}, by mask\n\n{table(counters)}")
        if label == "markov":
            text.append(f"## {label}, by pair left out\n\n{table(counters, by=1)}")
    report = "\n\n".join(["# Synthetic demo (checks the pipeline; not a research result)", *text])
    (out / "report.md").write_text(report + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m droidvestige.cli", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def command(name: str, *paths: str) -> argparse.ArgumentParser:
        q = sub.add_parser(name)
        for x in paths:
            q.add_argument(f"--{x}", type=Path, required=True)
        return q

    q = command("generate", "truth")
    q.add_argument("--runs", type=int, default=5)
    q.add_argument("--seed", type=int, default=0)
    command("mask", "truth", "obs").add_argument("--seeds", type=int, default=10)
    command("fit", "truth", "model").add_argument(
        "--leave-out", required=True, help="pair that must stay unseen, e.g. P7")
    command("predict", "obs", "model", "out")
    command("score", "truth", "obs", "pred")
    q = command("demo", "out")
    q.add_argument("--runs", type=int, default=5)
    q.add_argument("--seeds", type=int, default=10)
    q.add_argument("--seed", type=int, default=0)

    a = p.parse_args(argv)
    if a.cmd == "generate":
        generate(a.truth, a.runs, a.seed)
    elif a.cmd == "mask":
        mask(a.truth, a.obs, a.seeds)
    elif a.cmd == "fit":
        train = load_truth(a.truth)
        if a.leave_out not in {r.pair for r in train}:
            p.error(f"no pair {a.leave_out} in {a.truth}")
        _write(a.model, Markov().fit([r for r in train if r.pair != a.leave_out]).to_json())
    elif a.cmd == "predict":
        predict(a.obs, Markov.from_json(_read(a.model)), a.out)
    elif a.cmd == "score":
        counters = score_all(a.truth, a.obs, a.pred)
        print(table(counters), "\n\n" + table(counters, by=1))
    else:
        print(demo(a.out, a.runs, a.seeds, a.seed))


if __name__ == "__main__":
    main()
