"""Turn the raw logs of one run into a Recording.

Truth (which steps happened, and when) comes from the app's own oracle lines and from the
collector's commands. Evidence comes from the four sources. A log line becomes a record of a step
when its action fits and its time is close; how many lines were left over is reported.
"""
from __future__ import annotations

import json
import re
import struct
from collections import Counter
from datetime import datetime
from pathlib import Path

from .schema import SOURCES, Edge, Event, Record, Recording
from .synthetic import SCENARIOS

PACKAGE = "io.droidvestige.simulator"
STAGED = "staged.txt"
SERVER_IP, SERVER_PORT = bytes([10, 0, 2, 2]), 8080
BEFORE, AFTER = 0.2, 6.0  # how far, in seconds, a record may lie from the true start of its step

Found = tuple[float, str, str]  # time, source, step key

_EPOCH = re.compile(r"^\s*(\d{9,}\.\d+)\s")


def _logcat_time(line: str) -> float | None:
    m = _EPOCH.match(line)
    return float(m[1]) if m else None


def parse_oracle(text: str) -> dict[str, float]:
    steps = {}
    for line in text.splitlines():
        t = _logcat_time(line)
        m = re.search(r"DVORACLE\s*:\s*step (\w+)", line)
        if t is not None and m:
            if m[1] in steps:
                raise ValueError(f"step {m[1]} appears twice in the oracle log")
            steps[m[1]] = t
    return steps


def parse_runtime(text: str) -> list[Found]:
    out = []
    for line in text.splitlines():
        t = _logcat_time(line)
        if t is None:
            continue
        if re.search(r"DVRT\s*:\s*data\.read contacts", line):
            out.append((t, "runtime", "collect"))
        elif re.search(r"DVRT\s*:\s*sms\.send ", line):
            out.append((t, "runtime", "send"))
        elif "am_proc_start" in line and PACKAGE in line:
            out.append((t, "runtime", "start"))
    return out


_STRACE = re.compile(r"^(?:\[pid\s+\d+\]\s+)?(\d{9,}\.\d+)\s+(\w+)\((.*)$")


def parse_syscall(text: str) -> list[Found]:
    out, to_server = [], set()
    for line in text.splitlines():
        m = _STRACE.match(line)
        if not m:
            continue
        t, call, rest = float(m[1]), m[2], m[3]
        fd = re.match(r"\d+", rest)
        if call == "openat" and STAGED in rest:
            out.append((t, "syscall", "stage" if "O_WRONLY" in rest or "O_RDWR" in rest
                        else "reread"))
        elif call == "unlinkat" and STAGED in rest:
            out.append((t, "syscall", "delete"))
        elif call == "connect" and fd:
            if "htons(8080)" in rest and "10.0.2.2" in rest:
                to_server.add(fd[0])
            else:
                to_server.discard(fd[0])  # this number now belongs to another connection
        elif call in ("sendto", "write") and fd and fd[0] in to_server:
            out.append((t, "syscall", "send"))
    return out


def parse_network(pcap: bytes, clock_offset: float) -> list[Found]:
    """Packets that carry data to the server count as sending.

    The capture is stamped with the computer's clock; clock_offset turns that into device time.
    """
    order = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">"}.get(pcap[:4])
    if order is None or struct.unpack(order + "I", pcap[20:24])[0] != 1:
        raise ValueError("network.pcap is not a classic Ethernet capture")
    out, at = [], 24
    while at + 16 <= len(pcap):
        seconds, micros, size, _ = struct.unpack(order + "4I", pcap[at:at + 16])
        ip = pcap[at + 30:at + 16 + size]  # skip the record header and the Ethernet header
        ethertype = pcap[at + 28:at + 30]
        at += 16 + size
        if ethertype != b"\x08\x00" or len(ip) < 40 or ip[9] != 6 or ip[16:20] != SERVER_IP:
            continue
        ip_header = (ip[0] & 15) * 4
        tcp = ip[ip_header:]
        data = int.from_bytes(ip[2:4], "big") - ip_header - (tcp[12] >> 4) * 4
        if int.from_bytes(tcp[2:4], "big") == SERVER_PORT and data > 0:
            out.append((seconds + micros / 1e6 + clock_offset, "network", "send"))
    return out


def parse_filesystem(text: str) -> list[Found]:
    """inotifyd lines: time, event letters, folder, file name."""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[3] == STAGED and _EPOCH.match(line):
            step = {"n": "stage", "w": "stage", "d": "delete"}.get(parts[1])
            if step:
                out.append((float(parts[0]), "filesystem", step))
    return out


def parse_facts(meta: dict) -> list[Found]:
    out = [(float(meta[key]), "filesystem", step)
           for key, step in (("install_mtime", "install"), ("grant_mtime", "grant"))
           if re.fullmatch(r"\d+(\.\d+)?", meta.get(key, ""))]
    m = re.search(r"firstInstallTime=(\S+ \S+)", meta.get("install_dumpsys", ""))
    if m:
        t = datetime.strptime(f"{m[1]} {meta['timezone']}", "%Y-%m-%d %H:%M:%S %z").timestamp()
        out.append((max(t, meta["truth"]["install"]), "runtime", "install"))  # whole seconds only
    return out


def convert(raw: Path) -> tuple[Recording, str]:
    meta = json.loads((raw / "meta.json").read_text(encoding="utf-8"))
    read = lambda name: (raw / f"{name}.txt").read_text(encoding="utf-8", errors="replace")
    steps = SCENARIOS[meta["scenario"]]
    began = {**meta["truth"], **parse_oracle(read("oracle"))}
    if set(began) != {s.key for s in steps}:
        raise ValueError(f"steps in the log do not match the script: {sorted(began)}")

    found = (parse_facts(meta) + parse_runtime(read("runtime")) + parse_syscall(read("syscall"))
             + parse_network((raw / "network.pcap").read_bytes(), meta["clock_offset"]) + parse_filesystem(read("filesystem")))
    ids = {s.key: f"e{i}" for i, s in enumerate(steps, 1)}
    order = sorted(began.values()) + [meta["end"]]
    records, unused, count = [], Counter(), Counter()
    for t, source, step in sorted(found):
        begin = began[step]
        until = min(begin + AFTER, order[order.index(begin) + 1])
        if begin - BEFORE <= t <= until:
            count[step, source] += 1
            records.append(Record(f"{ids[step]}-{source}-{count[step, source]}",
                                  ids[step], source, t))
        else:
            unused[source] += 1

    first = {}
    for r in records:
        first[r.event] = min(r.t, first.get(r.event, r.t))
    lines = ["step      " + "".join(f"{s:>12}" for s in SOURCES)]
    lines += [f"{s.key:<10}" + "".join(f"{count[s.key, x] or '-':>12}" for x in SOURCES)
              for s in steps]
    lines.append("lines not matched to a step: "
                 + (", ".join(f"{k} {v}" for k, v in unused.items()) or "none"))
    report = "\n".join(lines)
    silent = [s.key for s in steps if ids[s.key] not in first]
    if silent:
        raise ValueError(f"no source recorded these steps: {', '.join(silent)}\n{report}")

    rec = Recording(
        raw.name, meta["scenario"][:-1], meta["scenario"], meta["start"], meta["end"],
        tuple(Event(ids[s.key], first[ids[s.key]], s.action, s.subject, s.object, s.stage)
              for s in steps),
        tuple(Edge(ids[c], ids[s.key], kind, rule) for s in steps for c, kind, rule in s.causes),
        tuple(records))
    rec.validate()
    return rec, report
