# Run scenario pair P7 in an Ubuntu VM on Windows 11

The Android Emulator runs inside an Ubuntu virtual machine (VM), and the VM runs on your Windows
PC. Everything here is benign: the scripts run only the P7 simulator app from this repository.

You need a 64-bit Intel or AMD PC with at least 32 GB of RAM and 100 GB of free disk space. If you
do not need a VM, [docs/windows.md](windows.md) is simpler. On a physical Ubuntu PC, start at step 3.

## 1. Create the VM (Windows)

Hyper-V needs Windows 11 Pro, Enterprise or Education. Check your edition under
**Settings > System > About**. On Windows 11 Home, use [docs/wsl.md](wsl.md) for P7, or see
[Without Hyper-V](#without-hyper-v).

Open PowerShell **as administrator**, turn on Hyper-V, and restart Windows:

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All
```

Download the [Ubuntu Desktop 24.04 LTS](https://ubuntu.com/download/desktop) image. Then, again as
administrator, change `$iso` to your file and create the VM:

```powershell
$vm  = "droidvestige"
$iso = "$HOME\Downloads\ubuntu-24.04-desktop-amd64.iso"
$dir = "C:\VMs\$vm"

New-VM -Name $vm -Generation 2 -MemoryStartupBytes 16GB -Path $dir `
  -NewVHDPath "$dir\disk.vhdx" -NewVHDSizeBytes 100GB -SwitchName "Default Switch"
Set-VM -Name $vm -StaticMemory -AutomaticCheckpointsEnabled $false
Set-VMProcessor -VMName $vm -Count 6 -ExposeVirtualizationExtensions $true
Set-VMFirmware -VMName $vm -SecureBootTemplate MicrosoftUEFICertificateAuthority
Add-VMDvdDrive -VMName $vm -Path $iso
Set-VMFirmware -VMName $vm -FirstBootDevice (Get-VMDvdDrive -VMName $vm)
Start-VM $vm
vmconnect localhost $vm
```

`ExposeVirtualizationExtensions` is the important setting. It turns on
[nested virtualization](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/enable-nested-virtualization),
which the emulator needs inside the VM. Use fewer than 6 cores if your PC has 8 threads or fewer.

## 2. Install Ubuntu (VM)

Follow the installer with its default choices. "Erase disk" refers only to the virtual disk. Do not
sign in to personal accounts in the VM, and do not share Windows folders with it.

## 3. Set up everything (Ubuntu)

Open a terminal in Ubuntu:

```bash
sudo apt update && sudo apt install -y git
git clone -b test https://github.com/qth24/DROIDVESTIGE
cd DROIDVESTIGE
scripts/setup_ubuntu.sh
```

The script installs Java, the Android SDK and an Android 15 emulator, then builds the app. It
downloads about 5 GB, asks for your Ubuntu password, and shows the Android licences for you to
accept. You can run it again if the download is interrupted. If it says that a restart is needed,
restart Ubuntu before the next step.

## 4. Run P7

```bash
cd ~/DROIDVESTIGE
scripts/run_p7.sh
```

The script starts the emulator, runs P7A and P7B, and stops the emulator. Allow 5 to 10 minutes.
Each run ends with a table that shows which source recorded each step. To watch the emulator
screen, use `scripts/run_p7.sh --window`.

To save the results as one file:

```bash
tar czf p7-results.tar.gz -C out real
```

Share `p7-results.tar.gz` in the project thread, also when a run stops with an error. Do not commit
it to GitHub.

## 5. Take the VM offline and save its state (Windows)

Do this only after step 4 has worked. Shut Ubuntu down first. Then, in PowerShell as administrator:

```powershell
New-VMSwitch -Name "Isolated" -SwitchType Private
Connect-VMNetworkAdapter -VMName droidvestige -SwitchName "Isolated"
Checkpoint-VM -Name droidvestige -SnapshotName "clean-offline"
```

A private switch has no connection to Windows, your home network or the Internet. P7 still works,
because its server runs inside the VM. To go back to the saved state, or online again:

```powershell
Restore-VMCheckpoint -VMName droidvestige -Name "clean-offline"
Connect-VMNetworkAdapter -VMName droidvestige -SwitchName "Default Switch"
```

An offline VM lowers the risk of running unsafe software, but does not remove it. The scripts here
do not support malware, and no sample may be run before the lecturer has approved it.

## Problems

| Message | What to do |
|---|---|
| `/dev/kvm is missing` | Shut the VM down, run the `Set-VMProcessor` line again, then start it |
| `you may not use /dev/kvm yet` | Restart Ubuntu |
| `Android did not start in 300 seconds` | Try `BOOT_SECONDS=900 scripts/run_p7.sh` |
| `the emulator closed` | Read `out/real/emulator.log` |

## Without Hyper-V

VirtualBox and VMware Workstation can also run the VM. Create one with the same memory, cores and
disk, and turn on nested virtualization:

- VirtualBox: **Settings > System > Processor > Enable Nested VT-x/AMD-V**.
- VMware: **Settings > Processors > Virtualize Intel VT-x/EPT or AMD-V/RVI**.

This may fail while Windows itself uses virtualization, for example for Memory Integrity or WSL.

Then continue from step 2. For step 5, set the network adapter to **Internal Network** (VirtualBox)
or a **LAN segment** (VMware) and take a snapshot.
