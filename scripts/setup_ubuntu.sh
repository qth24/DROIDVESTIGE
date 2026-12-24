#!/usr/bin/env bash
# Prepare Ubuntu 24.04 (x86_64) for the emulator runs: Java, Android SDK, one emulator, the app.
# Safe to run again; finished steps are skipped. Run it as your normal user, not with sudo.
set -euo pipefail

SDK="${ANDROID_HOME:-$HOME/Android/Sdk}"
AVD=droidvestige
IMAGE="system-images;android-35;google_apis;x86_64"   # Google APIs, not Google Play: allows root
TOOLS_ZIP=commandlinetools-linux-17093898_latest.zip
TOOLS_SHA256=c71a5ad028f8cd0ed744b0876beb0007f93d082a7ba3e215685bb2b6420da9d3
NEEDED_GB=25
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

step() { printf '\n== %s\n' "$*"; }
stop() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }

step "Checking this machine"
[ "$(id -u)" -ne 0 ] || stop "run this as your normal user; it asks for sudo when needed."
[ "$(uname -m)" = x86_64 ] || stop "an x86_64 machine is needed, this is $(uname -m)."
[ -e /dev/kvm ] || stop "/dev/kvm is missing, so the emulator cannot run.
In WSL, see the problems section of docs/wsl.md.
In a virtual machine, shut it down and turn on nested virtualization (see docs/ubuntu-vm.md).
On a physical machine, turn on Intel VT-x or AMD-V in the BIOS."
free_gb=$(df --output=avail -BG "$HOME" | tail -1 | tr -dc '0-9')
[ -d "$SDK/system-images" ] || [ "$free_gb" -ge "$NEEDED_GB" ] ||
    stop "$NEEDED_GB GB of free disk space is needed, $free_gb GB is left."
echo "OK: $(nproc) CPU cores, $(free -g | awk '/^Mem/{print $2}') GB RAM, $free_gb GB free"

step "Installing Ubuntu packages (sudo)"
sudo apt-get update -q
sudo apt-get install -yq ca-certificates curl unzip git python3 python3-pytest \
    openjdk-17-jdk-headless libpulse0 libnss3 libgl1 libxkbfile1 libxcomposite1 libxcursor1 \
    libxi6 libxtst6 libxcb-cursor0 libasound2t64
export JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64

step "Installing the Android command-line tools in $SDK"
if [ ! -x "$SDK/cmdline-tools/latest/bin/sdkmanager" ]; then
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    curl -fL --progress-bar -o "$tmp/tools.zip" \
        "https://dl.google.com/android/repository/$TOOLS_ZIP"
    echo "$TOOLS_SHA256  $tmp/tools.zip" | sha256sum -c --quiet || stop "the download is damaged."
    unzip -q "$tmp/tools.zip" -d "$tmp"
    mkdir -p "$SDK/cmdline-tools"
    mv "$tmp/cmdline-tools" "$SDK/cmdline-tools/latest"
fi
export ANDROID_HOME="$SDK"
bin="$SDK/cmdline-tools/latest/bin"

step "Android SDK licences: read them and answer y to accept"
"$bin/sdkmanager" --sdk_root="$SDK" --licenses

step "Installing the emulator and Android 15 (about 5 GB)"
"$bin/sdkmanager" --sdk_root="$SDK" platform-tools emulator \
    "platforms;android-35" "build-tools;35.0.0" "$IMAGE"

step "Creating the emulator '$AVD'"
if "$bin/avdmanager" list avd -c | grep -qx "$AVD"; then
    echo "It already exists."
else
    echo no | "$bin/avdmanager" create avd -n "$AVD" -k "$IMAGE" -d pixel_7
fi

step "Building the simulator app"
(cd "$REPO/simulator" && ./gradlew --console=plain -q assembleDebug)
ls -l "$REPO/simulator/app/build/outputs/apk/debug/app-debug.apk"

if [ ! -w /dev/kvm ]; then
    sudo usermod -aG kvm "$USER"
    step "Done. Restart Ubuntu once (in WSL: wsl --shutdown), so that you may use /dev/kvm. Then run: scripts/run_p7.sh"
else
    step "Done. Next: scripts/run_p7.sh"
fi
