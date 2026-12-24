"""Run the simulator app on an Android emulator and save the raw logs of four sources.

    python -m droidvestige.collect check
    python -m droidvestige.collect run --apk app-debug.apk --scenario P7A --out out/real

Only standard Python and adb are needed. It talks to emulators only, never to a real phone.
Raw logs go to <out>/raw/<run>/ and the converted recording to <out>/truth/recordings/.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .convert import PACKAGE, convert

PORT = 8080
ACCOUNT = "droidvestige"  # marks the fake contacts we create, so that only those are removed
FILES_DIR = f"/data/user/0/{PACKAGE}/files"
# Android 15 keeps permission grants in access.abx; older versions use the XML files.
GRANT_FILES = ("/data/misc_de/0/apexdata/com.android.permission/access.abx",
               "/data/misc_de/0/apexdata/com.android.permission/runtime-permissions.xml",
               "/data/system/users/0/runtime-permissions.xml")
TOOLS = ("strace", "inotifyd", "timeout")
MAX_SECONDS = 180
COMMAND_SECONDS = 180  # for one adb command


class Stop(Exception):
    """A problem that the person running this can fix."""


def find_adb() -> str:
    exe = "adb.exe" if os.name == "nt" else "adb"
    homes = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT")]
    if os.environ.get("LOCALAPPDATA"):
        homes.append(os.path.join(os.environ["LOCALAPPDATA"], "Android", "Sdk"))
    homes.append(Path.home() / "Android" / "Sdk")
    for home in filter(None, homes):
        path = Path(home) / "platform-tools" / exe
        if path.exists():
            return str(path)
    found = shutil.which("adb")
    if not found:
        raise Stop("adb was not found. Install Android Studio, or set ANDROID_HOME.")
    return found


def pick_emulator(devices: str) -> str:
    """Read `adb devices` output. Real phones are never chosen."""
    ready = [line.split()[0] for line in devices.splitlines()[1:]
             if line.startswith("emulator-") and line.split()[1:2] == ["device"]]
    if len(ready) != 1:
        raise Stop(f"Need exactly one running emulator, found {len(ready)}.")
    return ready[0]


class Device:
    def __init__(self):
        self.adb = find_adb()
        out = subprocess.run([self.adb, "devices"], capture_output=True, text=True).stdout
        self.serial = pick_emulator(out)

    def run(self, *args: str, check: bool = True) -> str:
        try:
            p = subprocess.run([self.adb, "-s", self.serial, *args], capture_output=True,
                               text=True, encoding="utf-8", errors="replace",
                               timeout=COMMAND_SECONDS)
        except subprocess.TimeoutExpired as e:
            raise Stop(f"the emulator is too slow or stuck: adb {' '.join(args)}") from e
        if check and p.returncode:
            raise Stop(f"adb {' '.join(args)} failed:\n{(p.stdout + p.stderr).strip()}")
        return p.stdout.strip()

    def shell(self, command: str, check: bool = True) -> str:
        return self.run("shell", command, check=check)

    def stream(self, command: str, path: Path) -> subprocess.Popen:
        with path.open("wb") as f:
            return subprocess.Popen([self.adb, "-s", self.serial, "shell", command],
                                    stdout=f, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL)

    def now(self) -> float:
        return float(self.shell("date +%s.%N"))

    def clock_offset(self) -> float:
        """Device clock minus this computer's clock, from the quickest of five tries."""
        tries = []
        for _ in range(5):
            before = time.time()
            device = self.now()
            after = time.time()
            tries.append((after - before, device - (before + after) / 2))
        return min(tries)[1]

    def start_capture(self) -> Path:
        """The emulator itself records the traffic (images do not ship tcpdump)."""
        name = f"droidvestige-{time.time_ns()}.pcap"
        answer = self.run("emu", "network", "capture", "start", name)
        path = re.search(r"capturing to (.*\S)", answer)  # newer emulators choose the folder
        if path:
            return Path(path[1])
        if "OK" not in answer:
            raise Stop(f"the emulator could not record traffic: {answer}")
        return Path(self.run("emu", "avd", "path").splitlines()[0]) / name


def check(d: Device) -> None:
    """Fail early, naming everything that is missing."""
    d.run("root", check=False)
    d.run("wait-for-device")
    problems = []
    if d.shell("id -u") != "0":
        problems.append("adb is not root. Use a 'Google APIs' image, not 'Google Play'.")
    if d.shell("getprop ro.hardware") not in ("ranchu", "goldfish"):
        problems.append("this device is not an Android emulator.")
    if int(d.shell("getprop ro.build.version.sdk")) < 31:
        problems.append("Android 12 (API 31) or newer is needed.")
    missing = [t for t in TOOLS if not d.shell(f"command -v {t}", check=False)]
    if missing:
        problems.append("the emulator image lacks: " + ", ".join(missing))
    if problems:
        raise Stop("\n".join(problems))
    print(f"OK: {d.serial}, Android {d.shell('getprop ro.build.version.release')}, "
          f"{d.shell('getprop ro.product.cpu.abi')}, tools: {', '.join(TOOLS)}")


class Receiver:
    """The fake server. It listens on this computer only; the emulator sees it as 10.0.2.2."""

    def __init__(self):
        bodies = self.bodies = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                bodies.append(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        try:
            self.server = HTTPServer(("127.0.0.1", PORT), Handler)
        except OSError as e:
            raise Stop(f"Port {PORT} is in use on this computer: {e}") from e
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


RAW = "content://com.android.contacts/raw_contacts"


def remove_contacts(d: Device, check: bool = True) -> None:
    # Without caller_is_syncadapter, Android only marks the rows as deleted and keeps them.
    d.shell(f"content delete --uri '{RAW}?caller_is_syncadapter=true"
            f"&account_name={ACCOUNT}&account_type={ACCOUNT}'", check=check)


def add_contacts(d: Device, names: list[str]) -> None:
    remove_contacts(d)
    for name in names:
        d.shell(f"content insert --uri {RAW} --bind account_type:s:{ACCOUNT} "
                f"--bind account_name:s:{ACCOUNT}")
    rows = d.shell(f"""content query --uri {RAW} --projection _id """
                   f"""--where "account_name='{ACCOUNT}'" """)
    ids = [line.rsplit("_id=", 1)[1].strip() for line in rows.splitlines() if "_id=" in line]
    if len(ids) != len(names):
        raise Stop(f"could not create the fake contacts:\n{rows}")
    for i, name in zip(ids, names):
        d.shell("content insert --uri content://com.android.contacts/data "
                f"--bind raw_contact_id:i:{i} "
                f"--bind mimetype:s:vnd.android.cursor.item/name --bind data1:s:{name}")


def wait_for(what: str, probe, seconds: float):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = probe()
        if value:
            return value
        time.sleep(1)
    raise Stop(f"timed out waiting for {what}")


def grant_time(d: Device, after: float) -> str:
    """When a permission file was last written, or "" if none was written since `after`."""
    times = d.shell("; ".join(f"date -r {f} +%s.%N 2>/dev/null" for f in GRANT_FILES),
                    check=False).split()
    newest = max(times, key=float, default="0")
    return newest if float(newest) >= after else ""


def run(d: Device, apk: Path, scenario: str, out: Path, seed: int) -> Path:
    check(d)
    if not apk.exists():
        raise Stop(f"no such file: {apk}")
    out.mkdir(parents=True, exist_ok=True)
    n = 1
    while (raw := out / "raw" / f"{scenario}-{n}").exists():
        n += 1
    raw.mkdir(parents=True)
    rng = random.Random(f"{scenario}/{n}/{seed}")
    token = f"DV_CANARY_{rng.getrandbits(48):012x}"
    print(f"Run {raw.name}")

    receiver, streams, truth, capture = Receiver(), {}, {}, None
    try:
        # The emulator does not record Wi-Fi traffic, so use its other network interface.
        d.shell("svc wifi disable")
        wait_for("the emulator to reach this computer", lambda: " 0% packet loss" in d.shell(
            "ping -c 1 -W 2 10.0.2.2", check=False), 60)
        d.run("uninstall", PACKAGE, check=False)
        add_contacts(d, [token, "DV_Test_Person"])
        d.run("logcat", "-b", "all", "-c", check=False)
        start = d.now()

        truth["install"] = d.now()
        d.run("install", "-t", str(apk))
        apk_path = d.shell(f"pm path {PACKAGE}").splitlines()[0].removeprefix("package:")
        facts = {"install_mtime": d.shell(f"date -r {apk_path} +%s.%N", check=False),
                 "install_dumpsys": d.shell(
                     f"dumpsys package {PACKAGE} | grep firstInstallTime", check=False),
                 "timezone": d.shell("date +%z")}
        time.sleep(rng.uniform(2, 6))

        truth["start"] = d.now()
        d.shell(f"am start -W -n {PACKAGE}/.MainActivity")
        pid = wait_for("the app to start", lambda: d.shell(f"pidof {PACKAGE}", check=False), 20)
        time.sleep(rng.uniform(2, 6))

        truth["grant"] = d.now()
        for permission in ("READ_CONTACTS", "SEND_SMS"):
            d.shell(f"pm grant {PACKAGE} android.permission.{permission}")
        # Android writes the permission file a moment later.
        facts["grant_mtime"] = wait_for(
            "Android to save the permission", lambda: grant_time(d, truth["grant"]), 20)
        time.sleep(2)

        # Each collector stops by itself on the device after MAX_SECONDS.
        streams["syscall"] = d.stream(
            f"exec timeout -s INT {MAX_SECONDS} strace -f -ttt -s 0 "
            f"-e trace=openat,unlinkat,connect,sendto,write -p {pid}", raw / "syscall.txt")
        capture = d.start_capture()
        streams["filesystem"] = d.stream(
            f"timeout {MAX_SECONDS} inotifyd - {FILES_DIR}:nwd | "
            'while read -r line; do echo "$(date +%s.%N) $line"; done', raw / "filesystem.txt")
        time.sleep(3)
        for name, p in streams.items():
            if p.poll() is not None:
                raise Stop(f"the {name} collector stopped:\n"
                           + (raw / f"{name}.txt").read_text(errors="replace")[-800:])

        d.shell(f"am start -n {PACKAGE}/.MainActivity --es scenario {scenario} "
                f"--el seed {rng.getrandbits(31)}")
        oracle = lambda: d.run("logcat", "-d", "-v", "epoch", "-s", "DVORACLE")
        text = wait_for("the scenario to finish",
                        lambda: t if any(w in (t := oracle()) for w in ("done", "failed"))
                        else None, 60)
        if "failed" in text:
            raise Stop("the app reported an error:\n" + text)
        time.sleep(3)
        end = d.now()
    finally:
        for name, p in streams.items():
            p.terminate()
        # Only ours: the patterns are our own arguments.
        d.shell(f"pkill -INT -f 'strace -f -ttt -s 0'; pkill -f 'inotifyd - {FILES_DIR}'",
                check=False)
        if capture:
            d.run("emu", "network", "capture", "stop", check=False)
            if capture.exists():
                shutil.move(capture, raw / "network.pcap")
        receiver.close()
        remove_contacts(d, check=False)

    facts["clock_offset"] = d.clock_offset()
    (raw / "oracle.txt").write_text(text, encoding="utf-8")
    (raw / "runtime.txt").write_text(
        d.run("logcat", "-d", "-v", "epoch", "-s", "DVRT") + "\n"
        + d.run("logcat", "-d", "-b", "events", "-v", "epoch", "-s", "am_proc_start"),
        encoding="utf-8")
    (raw / "meta.json").write_text(json.dumps({
        "scenario": scenario, "run": n, "start": start, "end": end, "truth": truth, **facts,
        "android": d.shell("getprop ro.build.fingerprint"),
        "token_received": token.encode() in b"".join(receiver.bodies)}, indent=1),
        encoding="utf-8")
    return raw


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m droidvestige.collect", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="is the emulator ready?")
    q = sub.add_parser("run", help="run one scenario and convert its logs")
    q.add_argument("--apk", type=Path, required=True)
    q.add_argument("--scenario", choices=["P7A", "P7B"], required=True)
    q.add_argument("--out", type=Path, required=True)
    q.add_argument("--seed", type=int, default=0)
    q = sub.add_parser("convert", help="convert raw logs again, without the emulator")
    q.add_argument("--raw", type=Path, required=True)
    q.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    try:
        if a.cmd == "check":
            check(Device())
            return
        raw = a.raw if a.cmd == "convert" else run(Device(), a.apk, a.scenario, a.out, a.seed)
        rec, report = convert(raw)
        path = a.out / "truth" / "recordings" / f"{rec.id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rec.to_json(), indent=1), encoding="utf-8")
        print(report)
        print(f"Raw logs:  {raw}\nRecording: {path}")
    except (Stop, ValueError) as e:
        sys.exit(f"STOPPED: {e}")


if __name__ == "__main__":
    main()
