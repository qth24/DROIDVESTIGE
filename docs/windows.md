# Run scenario pair P7 on Windows 11

You run a benign app in the Android Emulator while a script collects its logs. No malware is
involved. The app runs only in an emulator, reads only fake contacts that the script creates, and
sends data only to your own computer.

## 1. Install the software

1. [Android Studio](https://developer.android.com/studio).
2. [Python](https://www.python.org/downloads/windows/) 3.10 or newer. Select
   **Add python.exe to PATH** in the installer.
3. [Git](https://git-scm.com/download/win).

Open PowerShell and get the code:

```powershell
git clone -b test https://github.com/qth24/DROIDVESTIGE
cd DROIDVESTIGE
```

## 2. Create an emulator

In Android Studio, open **Device Manager** and create a virtual device:

- Device: any Pixel model.
- System image: **Google APIs**, **x86_64**, Android 12 or newer. Android 15 (API 35) is recommended.
- Do not choose an image labelled **Google Play**, because it does not allow root access.

Start the emulator and wait for the home screen. Run only one emulator. Then check it:

```powershell
python -m droidvestige.collect check
```

Continue if you see `OK`. If you see `STOPPED`, the text after it says what is missing. If you see a
`WARNING` about tcpdump, you can still continue, but the network source will be empty.

## 3. Build the app

In Android Studio, choose **Open** and select the `simulator` folder. Wait for the sync to finish,
then choose **Build > Generate App Bundles or APKs > Generate APKs**. The result is
`simulator\app\build\outputs\apk\debug\app-debug.apk`.

## 4. Run and collect logs

```powershell
$apk = "simulator\app\build\outputs\apk\debug\app-debug.apk"
python -m droidvestige.collect run --apk $apk --scenario P7A --out out\real
python -m droidvestige.collect run --apk $apk --scenario P7B --out out\real
```

Each run takes about a minute. P7A sends data to your computer over HTTP. P7B sends a simulated SMS
from the emulator to itself. Do not touch the emulator while the script is running.

Each run ends with a table that shows which source recorded each step.

## 5. Share the results

Zip the `out\real` folder and share it in the project thread. Do not commit it to GitHub. If the
script stops early, share a screenshot of the error and the `out\real\raw` folder.
