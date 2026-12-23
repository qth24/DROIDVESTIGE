# Chạy kịch bản P7 trên Windows 11

Bạn chạy một app vô hại trên Android Emulator, và script thu log của nó. Không có malware ở bước này.
App chỉ chạy trong emulator, chỉ đọc danh bạ giả do script tạo, và chỉ gửi về chính máy bạn.

## 1. Cài phần mềm

1. [Android Studio](https://developer.android.com/studio).
2. [Python](https://www.python.org/downloads/windows/) 3.10 trở lên. Khi cài, chọn **Add python.exe to PATH**.
3. [Git](https://git-scm.com/download/win).

Mở PowerShell và lấy code:

```powershell
git clone -b test https://github.com/qth24/DROIDVESTIGE
cd DROIDVESTIGE
```

## 2. Tạo emulator

Trong Android Studio, mở **Device Manager** và tạo thiết bị ảo mới:

- Thiết bị: một mẫu Pixel.
- System image: **Google APIs**, kiến trúc **x86_64**, Android 12 trở lên. Nên chọn Android 15 (API 35).
- Không chọn image có chữ **Google Play**, vì image đó không cho lấy root.

Bật emulator và chờ đến màn hình chính. Chỉ bật một emulator. Sau đó kiểm tra:

```powershell
python -m droidvestige.collect check
```

Nếu thấy `OK` thì làm tiếp. Nếu thấy `STOPPED`, dòng sau nó cho biết còn thiếu gì.
Nếu thấy `WARNING` về tcpdump, bạn vẫn chạy được, nhưng nguồn network sẽ trống. Báo lại để xử lý.

## 3. Build app

Trong Android Studio, chọn **Open** và mở thư mục `simulator`. Chờ sync xong, rồi chọn
**Build > Generate App Bundles or APKs > Generate APKs**. File tạo ra là
`simulator\app\build\outputs\apk\debug\app-debug.apk`.

## 4. Chạy và thu log

```powershell
$apk = "simulator\app\build\outputs\apk\debug\app-debug.apk"
python -m droidvestige.collect run --apk $apk --scenario P7A --out out\real
python -m droidvestige.collect run --apk $apk --scenario P7B --out out\real
```

Mỗi lần chạy mất khoảng một phút. P7A gửi qua HTTP về máy bạn. P7B gửi SMS giả lập từ emulator đến
chính nó. Đừng bấm gì trong emulator khi script đang chạy.

Cuối mỗi lần chạy có một bảng cho biết từng bước được nguồn nào ghi lại.

## 5. Gửi kết quả

Nén thư mục `out\real` và gửi lại trong thread. Không commit thư mục này lên GitHub.
Nếu script dừng giữa chừng, gửi ảnh chụp thông báo lỗi và thư mục `out\real\raw`.
