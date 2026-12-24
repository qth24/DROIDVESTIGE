# DROIDVESTIGE

Reconstruct the attack chain of Android malware when only part of the forensic evidence survives.

This is the first small end-to-end flow: create synthetic logs, hide part of them, let a model
guess what was hidden, then score the guess. It needs no emulator and no GPU. This repository
contains no malware.

To collect real logs from the simulator app, follow one of these guides:

- [docs/wsl.md](docs/wsl.md): WSL 2 on Windows 11, Home or Pro. The simplest option.
- [docs/ubuntu-vm.md](docs/ubuntu-vm.md): an Ubuntu VM on Windows 11 Pro, or a physical Ubuntu PC.
- [docs/windows.md](docs/windows.md): directly on Windows 11.

## Quick start

You need Python 3.10 or newer. The main package has no other dependencies.

```bash
python -m droidvestige.cli demo --out out/demo
```

The results are in `out/demo/report.md`. To run the tests:

```bash
pip install pytest
python -m pytest
```

## Components

| Part | Location | What it does |
|---|---|---|
| Schema | `droidvestige/schema.py` | Defines events, edges and records; merges surviving records into events |
| Synthetic logs | `droidvestige/synthetic.py` | Four scenario pairs (P4, P6, P7, P9); halves A and B differ in one step |
| Masking | `droidvestige/masking.py` | M1 random loss, M2 source loss, M3 stage loss, M4 loss of the oldest records |
| Baselines | `droidvestige/baselines.py` | Copy, random guess, Markov |
| Scoring | `droidvestige/scoring.py` | HER, ERR_h, edge F1, Unknown, Brier |
| Simulator app | `simulator/` | Benign app that runs pair P7 in an emulator |
| Log collection | `droidvestige/collect.py` | Runs the app and saves logs from four sources |
| Ubuntu scripts | `scripts/` | Install everything the emulator needs; run P7A and P7B |
| Log conversion | `droidvestige/convert.py` | Converts real logs to the common format |

You can also run each step on its own with `generate`, `mask`, `fit`, `predict` and `score`. The
`predict` command takes only the `obs/` folder, not `truth/`, so a model cannot read the answers.

## Reading the results

- **HER** (hallucinated event rate): the share of inferred events that are wrong. Lower is better.
- **ERR_h**: the share of hidden events that were recovered correctly. Higher is better.
- **ERR_h_ceiling**: the highest ERR_h that is possible. If every log line that mentions a file is
  gone, no model can name that file.
- `-` means the value is undefined, for example HER when a model infers no event.

## Current limitations

1. **The demo uses synthetic logs.** Its numbers only show that the code works. They are not
   research results.
2. **Log collection has only been tried on one emulator image**: Android 15 (API 35), Google APIs,
   x86_64, on Linux and without hardware acceleration, using longer time limits than the defaults.
   It has not been run on Windows yet.
3. **Every scenario has 8 events**, so counting the visible events reveals how many are hidden.
   Markov does not use this, but an LSTM or a Transformer could learn it. This must be fixed before
   training such models. An `xfail` test records the problem.
4. **Edge rules X1 to X5 are proposals** that have not been approved. They are defined at the top of
   `droidvestige/synthetic.py`.
5. **The thresholds are guesses**: events merge within 60 s, the link window is 60 s, and Markov
   needs at least 3 occurrences and a 50% share. They have not been tuned on a development set.
6. **Unknown is scored against the scenario library**, so it is valid for scripted scenarios only,
   not for real malware.
7. The Contradictory state and the verifier are not implemented yet.
