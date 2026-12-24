#!/usr/bin/env bash
# Start the emulator, run P7A and P7B once each, and stop the emulator again.
# Usage: scripts/run_p7.sh [--window] [output folder]      (default output: out/real)
set -euo pipefail

export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
AVD=droidvestige
BOOT_SECONDS="${BOOT_SECONDS:-300}"
display=(-no-window)
if [ "${1:-}" = --window ]; then display=(); shift; fi
out="$(realpath -m "${1:-out/real}")"
cd "$(dirname "${BASH_SOURCE[0]}")/.."

adb="$ANDROID_HOME/platform-tools/adb"
apk=simulator/app/build/outputs/apk/debug/app-debug.apk
stop() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }

[ -x "$adb" ] && [ -f "$apk" ] || stop "run scripts/setup_ubuntu.sh first."
[ -w /dev/kvm ] || stop "you may not use /dev/kvm yet. Restart Ubuntu (in WSL: wsl --shutdown), then try again."
! "$adb" devices | grep -q '^emulator-' || stop "an emulator is already running. Close it first."

mkdir -p "$out"
echo "Starting the emulator; its log is $out/emulator.log"
# -wipe-data gives every session the same clean device.
"$ANDROID_HOME/emulator/emulator" -avd "$AVD" -port 5554 -wipe-data -no-snapshot -no-boot-anim \
    -no-audio -gpu swiftshader_indirect "${display[@]}" > "$out/emulator.log" 2>&1 &
emulator=$!
trap '"$adb" -s emulator-5554 emu kill > /dev/null 2>&1 || true; wait "$emulator" || true' EXIT

for ((waited = 0; ; waited += 3)); do
    kill -0 "$emulator" 2> /dev/null || stop "the emulator closed:
$(tail -5 "$out/emulator.log")"
    booted=$("$adb" -s emulator-5554 shell getprop sys.boot_completed 2> /dev/null || true)
    [ "${booted//[$'\r\n']/}" != 1 ] || break
    [ "$waited" -lt "$BOOT_SECONDS" ] || stop "Android did not start in $BOOT_SECONDS seconds."
    sleep 3
done
sleep 15   # let the services that start after boot settle

for scenario in P7A P7B; do
    python3 -m droidvestige.collect run --apk "$apk" --scenario "$scenario" --out "$out"
done
echo "Finished. Results: $out"
