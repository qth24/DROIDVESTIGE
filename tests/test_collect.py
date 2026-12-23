"""Parsers, on hand-written lines in the documented formats. No device is involved, so these tests
do not show that a given emulator image prints exactly this."""
import json

import pytest

from droidvestige.collect import Receiver, Stop, pick_emulator
from droidvestige.convert import convert
from droidvestige.masking import all_masks, observe
from droidvestige.schema import build_events

T = 1766468000
F = "/data/user/0/io.droidvestige.simulator/files"
ORACLE = "\n".join(f"      {T + s}.100  4242  4260 I DVORACLE: {m}" for s, m in [
    (30, "step collect"), (34, "step stage"), (38, "step reread"), (42, "step send"),
    (46, "step delete"), (47, "done")])
SYSCALL = f"""strace: Process 4242 attached with 21 threads
[pid  4260] {T + 34}.110000 openat(AT_FDCWD, "{F}/staged.txt", O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC, 0666) = 88
[pid  4260] {T + 34}.111000 write(88, ""..., 40) = 40
[pid  4260] {T + 38}.110000 openat(AT_FDCWD, "{F}/staged.txt", O_RDONLY|O_CLOEXEC) = 88
[pid  4260] {T + 42}.110000 connect(90, {{sa_family=AF_INET6, sin6_port=htons(8080), sin6_flowinfo=htonl(0), inet_pton(AF_INET6, "::ffff:10.0.2.2", &sin6_addr), sin6_scope_id=0}}, 28) = -1 EINPROGRESS (Operation now in progress)
[pid  4260] {T + 42}.120000 sendto(90, ""..., 180, 0, NULL, 0) = 180
[pid  4260] {T + 46}.110000 unlinkat(AT_FDCWD, "{F}/staged.txt", 0) = 0
"""
NETWORK = f"""tcpdump: listening on any
{T + 42}.112000 eth0  Out IP 10.0.2.15.41000 > 10.0.2.2.8080: Flags [S], seq 1, win 65535, length 0
{T + 42}.121000 eth0  Out IP 10.0.2.15.41000 > 10.0.2.2.8080: Flags [P.], seq 1:181, ack 1, win 343, length 180: HTTP: POST / HTTP/1.1
{T + 42}.125000 eth0  In  IP 10.0.2.2.8080 > 10.0.2.15.41000: Flags [P.], seq 1:60, ack 181, win 65535, length 59: HTTP
"""
FILESYSTEM = f"""{T + 34}.115000000 n\t{F}\tstaged.txt
{T + 34}.118000000 w\t{F}\tstaged.txt
{T + 46}.115000000 d\t{F}\tstaged.txt
"""
RUNTIME = f"""--------- beginning of main
      {T + 30}.105  4242  4260 I DVRT    : data.read contacts
--------- beginning of events
      {T + 10}.200   600   700 I am_proc_start: [0,4242,10200,io.droidvestige.simulator,top-activity,{{x}}]
"""


def write_run(folder, scenario="P7A", **changes):
    raw = folder / f"{scenario}-1"
    raw.mkdir()
    texts = {"oracle": ORACLE, "syscall": SYSCALL, "network": NETWORK,
             "filesystem": FILESYSTEM, "runtime": RUNTIME, **changes}
    for name, text in texts.items():
        (raw / f"{name}.txt").write_text(text)
    (raw / "meta.json").write_text(json.dumps({
        "scenario": scenario, "run": 1, "start": T, "end": T + 50.0,
        "truth": {"install": T + 1.0, "start": T + 10.0, "grant": T + 20.0},
        "install_mtime": f"{T + 2}.5", "grant_mtime": f"{T + 20}.9", "timezone": "+0000",
        "install_dumpsys": ""}))
    return raw


def test_http_run_becomes_a_recording(tmp_path):
    rec, report = convert(write_run(tmp_path))
    assert "not matched to a step: none" in report
    assert [e.action for e in rec.events] == [
        "pkg.install", "proc.start", "perm.grant", "data.read", "file.write", "file.read",
        "net.send", "file.delete"]
    send = {r.source for r in rec.records if r.event == "e7"}
    assert send == {"network", "syscall"}
    seen = build_events(observe(rec, all_masks(rec, seeds=1)[0]).records)
    assert [e.action for e in seen] == [e.action for e in rec.events]


def test_sms_run_becomes_a_recording(tmp_path):
    sms = f"      {T + 42}.105  4242  4260 I DVRT    : sms.send 5554\n"
    no_server = "\n".join(x for x in SYSCALL.splitlines() if "(90," not in x)
    rec, _ = convert(write_run(tmp_path, "P7B", network="", syscall=no_server,
                               runtime=RUNTIME + sms))
    assert rec.events[6].action == "sms.send"
    assert {r.source for r in rec.records if r.event == "e7"} == {"runtime"}


def test_a_step_without_evidence_is_an_error_not_a_silent_gap(tmp_path):
    with pytest.raises(ValueError, match="no source recorded these steps: collect"):
        convert(write_run(tmp_path, runtime=RUNTIME.split("--------- beginning of events")[0]
                          .replace("DVRT", "other")
                          + RUNTIME.split("beginning of events")[1]))


def test_a_reused_descriptor_is_not_taken_for_sending(tmp_path):
    other = (f'[pid  4260] {T + 43}.000000 connect(90, {{sa_family=AF_UNIX, sun_path="x"}}, 9) = 0\n'
             f'[pid  4260] {T + 43}.100000 write(90, ""..., 5) = 5\n')
    rec, _ = convert(write_run(tmp_path, syscall=SYSCALL + other))
    assert sum(r.event == "e7" and r.source == "syscall" for r in rec.records) == 1


def test_real_phones_are_never_chosen():
    head = "List of devices attached\n"
    assert pick_emulator(head + "R58M123\tdevice\nemulator-5554\tdevice\n") == "emulator-5554"
    for bad in ("R58M123\tdevice\n", "emulator-5554\toffline\n", "",
                "emulator-5554\tdevice\nemulator-5556\tdevice\n"):
        with pytest.raises(Stop):
            pick_emulator(head + bad)


def test_receiver_listens_on_this_computer_only():
    r = Receiver()
    try:
        assert r.server.server_address[0] == "127.0.0.1"
    finally:
        r.close()
