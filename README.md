# DROIDVESTIGE

Dựng lại chuỗi tấn công của Android malware khi chỉ còn một phần forensic evidence.

Đây là luồng nhỏ đầu tiên: tạo log giả, che bớt, cho model đoán phần bị che, rồi chấm điểm.
Phần này không cần emulator hay GPU. Repo không chứa malware.

Để thu log thật từ app mô phỏng trên Windows 11, xem [docs/windows.md](docs/windows.md).

## Chạy thử

Cần Python 3.10 trở lên. Phần chính không cần cài thêm thư viện.

```bash
python -m droidvestige.cli demo --out out/demo
```

Kết quả nằm ở `out/demo/report.md`. Để chạy test:

```bash
pip install pytest
python -m pytest
```

## Các bước

| Bước | File | Việc làm |
|---|---|---|
| Schema | `droidvestige/schema.py` | Định nghĩa event, edge, record; gộp record còn sót thành event |
| Log giả | `droidvestige/synthetic.py` | 4 cặp kịch bản P4, P6, P7, P9; hai nửa A và B chỉ khác nhau một bước |
| Che log | `droidvestige/masking.py` | M1 ngẫu nhiên, M2 mất cả nguồn, M3 mất stage, M4 mất phần cũ nhất |
| Baseline | `droidvestige/baselines.py` | Copy, đoán ngẫu nhiên, Markov |
| Chấm điểm | `droidvestige/scoring.py` | HER, ERR_h, Edge F1, Unknown, Brier |
| App mô phỏng | `simulator/` | Chạy cặp P7 trong emulator, vô hại |
| Thu log | `droidvestige/collect.py` | Chạy app và lưu log của 4 nguồn |
| Đổi log | `droidvestige/convert.py` | Đổi log thật về định dạng chung |

Có thể chạy từng bước bằng `generate`, `mask`, `fit`, `predict`, `score`. Lệnh `predict` chỉ nhận
thư mục `obs/`, không nhận `truth/`, nên model không đọc được đáp án.

## Đọc kết quả

- **HER**: trong các event model suy ra, bao nhiêu phần là bịa. Càng thấp càng tốt.
- **ERR_h**: trong các event bị che, bao nhiêu phần được tìm lại đúng. Càng cao càng tốt.
- **ERR_h_ceiling**: mức ERR_h cao nhất có thể đạt. Nếu mọi log nhắc đến một file đều mất, không
  model nào gọi đúng tên file đó được.
- Dấu `-` nghĩa là không tính được, ví dụ HER khi model không suy ra event nào.

## Giới hạn hiện tại

1. **Đây là log giả.** Số liệu chỉ cho biết code chạy đúng, không dùng làm kết quả nghiên cứu.
2. **Mọi kịch bản đều có 8 event.** Chỉ cần đếm event còn lại là biết đã mất bao nhiêu. Markov không
   dùng thông tin này, nhưng LSTM hay Transformer có thể học theo. Phải sửa trước khi train chúng.
   Một test `xfail` đang ghi lại lỗi này.
3. **Các edge rule X1 đến X5 là đề xuất**, chưa được duyệt. Định nghĩa nằm ở đầu file
   `droidvestige/synthetic.py`.
4. **Các ngưỡng là phỏng đoán**: gộp event trong 60 s, window 60 s, Markov cần ít nhất 3 lần và 50%.
   Chúng chưa được chọn trên tập dev.
5. **Unknown được chấm dựa trên thư viện kịch bản**, nên chỉ đúng với kịch bản tự viết, không dùng
   được cho malware thật.
6. Chưa có trạng thái Contradictory và verifier.
