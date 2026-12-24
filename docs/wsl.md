# Run scenario pair P7 in WSL 2 on Windows 11 (Home or Pro)

WSL 2 runs Ubuntu inside Windows. It works on Windows 11 Home, needs no extra software, and leaves
the Windows security settings as they are. You need 16 GB of RAM (32 GB is better) and 40 GB of
free disk space.

**Use WSL for the benign P7 app only.** WSL is not an isolated lab: by default, programs in it can
read your Windows files and start Windows programs. Never run malware in it.

## 1. Install Ubuntu (Windows)

Open PowerShell **as administrator**:

```powershell
wsl --install -d Ubuntu-24.04
```

Restart Windows if you are asked to. Then open **Ubuntu 24.04** from the Start menu, and choose a
user name and a password. The password stays invisible while you type it.

If you installed WSL earlier, run `wsl --update`, and check that `wsl -l -v` shows version 2.

## 2. Set up everything (Ubuntu)

```bash
cd ~
sudo apt update && sudo apt install -y git
git clone -b test https://github.com/qth24/DROIDVESTIGE
cd DROIDVESTIGE
scripts/setup_ubuntu.sh
```

Keep the repository in your Ubuntu home folder, not under `/mnt/c`, which is much slower. The script
downloads about 5 GB, asks for your Ubuntu password, and shows the Android licences for you to
accept. You can run it again if it is interrupted.

If it says that a restart is needed, run `wsl --shutdown` in PowerShell and open Ubuntu again.

## 3. Run P7

```bash
cd ~/DROIDVESTIGE
scripts/run_p7.sh
```

Allow 5 to 10 minutes. Each run ends with a table that shows which source recorded each step.

## 4. Share the results

```bash
tar czf p7-results.tar.gz -C out real
explorer.exe .
```

The second command opens the folder in Windows. Share `p7-results.tar.gz` in the project thread,
also when a run stops with an error. Do not commit it to GitHub.

## Problems

| Message | What to do |
|---|---|
| `/dev/kvm is missing` | Turn on Intel VT-x or AMD-V in the BIOS, and run `wsl --update` and `wsl --shutdown`. If the file `.wslconfig` in your Windows user folder contains `nestedVirtualization=false`, remove that line |
| `you may not use /dev/kvm yet` | Run `wsl --shutdown`, then open Ubuntu again |
| `Android did not start in 300 seconds` | Try `BOOT_SECONDS=900 scripts/run_p7.sh` |
| `the emulator closed` | Read `out/real/emulator.log` |

Nested virtualization is [on by default](https://learn.microsoft.com/windows/wsl/wsl-config) in WSL 2
on Windows 11.
