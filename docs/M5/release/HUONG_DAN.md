# Hướng dẫn sử dụng và kiểm chứng M5

[Trang chính](../../../README.md) · [Trình chiếu](#trinh-chieu) · [Kiểm tra log](#kiem-log) · [Đọc kết quả](#doc-ket-qua) · [Chạy SITL mới](SITL.md)

<a name="trinh-chieu"></a>

## 1. Xem hoặc trình chiếu

**Chỉ cần đọc?** [Mở bản PDF 48 trang](N01_M5_BAO_VE.pdf). Không cần cài phần mềm.

1. Tải [bản HTML Full HD](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.1/N01_M5_BAO_VE.html) về máy.
2. Mở tệp bằng Chrome và nhấn **F11**. Video đã nằm trong tệp, không cần mạng khi chiếu.
3. Dùng **phím phải** để sang ý tiếp theo, **phím trái** để lùi. Mỗi hoạt ảnh tự dừng ở hình cuối.

| Muốn làm gì? | Thao tác |
|---|---|
| Xem demo 22 giây | Gõ `32` rồi nhấn `Enter` |
| Tạm dừng hoặc phát tiếp | `P` |
| Phát lại | `R` |
| Xem phim có thuyết minh | Gõ `48`, nhấn `Enter` rồi bấm vào hình |

Bài chính kết thúc ở trang 44. Trang 45–48 là phụ lục.

<details>
<summary>PowerPoint, ONLYOFFICE và phim rời</summary>

- [PowerPoint có video](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.1/N01_M5_BAO_VE.pptx): 34 minh họa và 2 phim. Khả năng tự phát tùy phần mềm.
- [Bản tương thích ONLYOFFICE](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.1/N01_M5_BAO_VE_ONLYOFFICE.pptx): dùng ảnh động cho các bước ngắn; độ phân giải thấp hơn bản HTML.
- [PowerPoint tĩnh](N01_M5_BAO_VE.pptx): bản nhẹ, hiển thị hình cuối ở từng bước.
- [Phim Full HD rời](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.1/N01_Demo_M4_DaGoc.mp4): dùng khi phần mềm không phát được phim có tiếng.

</details>

<a name="kiem-log"></a>

## 2. Kiểm lại số liệu trong 5 bước

Mục này **chỉ đọc nhật ký bay**, không cần drone, PX4, Gazebo, MAVSDK hay Docker.

Chuẩn bị Linux, `unzip`, Python 3.12 và [uv](https://docs.astral.sh/uv/getting-started/installation/). Nếu đã có `venv` và `pip`, có thể bỏ qua `uv`.

### Bước 1. Tải hai gói và tệp kiểm tra

Lưu cả ba tệp vào **một thư mục trống**, rồi mở Terminal tại đó.

| Tệp từ `m5-v1.0` | Dùng để làm gì? |
|---|---|
| [N01_M5_SOURCE.zip](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/N01_M5_SOURCE.zip) | Mã chấm điểm và cấu hình |
| [N01_M5_LOGS.zip](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/N01_M5_LOGS.zip) | Nhật ký ULog, CSV và các mốc nhiệm vụ |
| [SHA256SUMS](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/SHA256SUMS) | Kiểm tra hai tệp tải về |

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

**Kiểm tra:** cả hai ZIP phải có chữ `OK`. Thiếu một dòng hoặc có `FAILED` thì dừng, tải lại tệp tương ứng.

> Hai gói *Source code* GitHub tự tạo không chứa ULog. Đừng dùng tệp `SHA256SUMS` của `m5-v1.1` để kiểm gói log `m5-v1.0`.

### Bước 2. Giải nén chung một thư mục

```bash
unzip -qn N01_M5_SOURCE.zip
unzip -qn N01_M5_LOGS.zip
```

**Kiểm tra:** có cả `src/check_m5.py` và `sim/evidence/m4_manifest.json`.

Nếu đã clone đúng tag `m5-v1.0` vào thư mục mới, chỉ giải nén gói LOGS ở gốc bản clone, rồi tiếp tục bước 3.

### Bước 3. Tạo môi trường Python riêng

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python numpy==2.5.4 pyulog==1.3.0
```

<details>
<summary>Không dùng uv? Thay hai lệnh trên bằng venv và pip</summary>

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install numpy==2.5.4 pyulog==1.3.0
```

Nếu Ubuntu báo thiếu `ensurepip`, cần gói `python3.12-venv` hoặc dùng cách `uv` ở trên.

</details>

Kiểm tra hai thư viện trước khi chạy:

```bash
.venv/bin/python -c "import numpy, pyulog; print('OK')"
```

**Kết quả:** `OK`. Hai bước sau không cần mạng.

### Bước 4. Chạy bộ kiểm thử

```bash
.venv/bin/python src/check_m5.py
```

**Kết quả cần thấy:** 3 dòng `self-check PASS`, 14 kiểm thử `OK` và dòng cuối:

```text
Replay matched. M4 #16 remains unmeasurable. No hardware tested.
```

Ca M4 số 16 chỉ còn CSV, thiếu JSON và ULog. Công cụ giữ ca này trong thống kê, không tính là đạt.

### Bước 5. Tính lại từ ULog bằng chương trình độc lập

```bash
.venv/bin/python docs/M5/doi_chieu.py .
```

**Cách đọc:** tìm ba dòng bắt đầu bằng `20261226_`. Giá trị thứ tư trong mỗi danh sách là độ lệch tâm lớn nhất theo mét.

| Lần đo | Thời gian giữ | Lệch tâm lớn nhất |
|---|---:|---:|
| Lần 1 | 30,008 s | 0,135 m |
| Lần 2 | 30,028 s | 0,197 m |
| Lần 3 | 30,024 s | 0,207 m |

Đối chiếu Bảng 11.2, 11.3 và 12.1 trong [báo cáo](N01_M5_BAO_CAO.pdf). Chạy lại phép tính không tạo thêm chuyến bay.

<details>
<summary>Đã có ảnh Docker của nhóm?</summary>

Từ gốc thư mục giải nén, có thể thay bước 4 bằng lệnh chỉ đọc, không dùng mạng:

```bash
docker run --rm --network none -v "$PWD:/workspace:ro" -w /workspace n01-px4-sitl:v1.16.0 python src/check_m5.py
```

</details>

<a name="doc-ket-qua"></a>

## 3. Đọc kết quả và giới hạn

Trong [báo cáo](N01_M5_BAO_CAO.pdf), mục 1.5 nêu phần nhóm làm và mục 6.6 giải thích cách bù cao độ. Chương 9, 10, 11 lần lượt trình bày M3, M4, M5. Mục 11.5 nêu giới hạn khi so sánh ba lần thử.

- **Giữ vị trí:** đo từ tâm lệnh, không đặt lại gốc lúc bắt đầu giữ. Độ cao chuẩn trong ba lần đo là 1,202–1,227 m. Bán kính ngang tối đa 0,50 m là cách kiểm nhóm đề xuất.
- **Hình vuông:** 12 lượt đến đỉnh đều trong bán kính đề xuất, nhưng độ dài đo được chỉ 1,9151–1,9605 m. Nhóm chưa xác định nguyên nhân hụt cạnh.
- **Thử lỗi:** đo từ thời điểm ngắt tín hiệu, không phải tâm lệnh. Mất luồng quang ghi `DESCEND` và trôi ngang 0,496 m. Mất tầm đo hoặc liên kết ghi `AUTO_LAND`. Mỗi lỗi chỉ thử một lần.
- **Phạm vi:** cả ba ca lỗi đều hủy. G1 chưa đóng. Không suy ra tỷ lệ thành công chung từ ba lượt M5. Chưa thử trên bàn hoặc bay thật.

<details>
<summary>Nguồn số liệu, mã lượt thử và quy ước</summary>

| Dữ liệu | Tra ở đâu? |
|---|---|
| Ba lần M5 (085532, 090405, 090909 UTC ngày 26/12) | [Kết quả từng lần](../../../sim/evidence/m5_trials_summary.json) |
| Ba phép thử lỗi riêng | [Trạng thái và thời gian phản ứng](../../../sim/evidence/m5_faults/analysis.json) |
| 17 lần khởi chạy M4 | [Bảng tổng hợp, gồm cả các lần hủy](../../../sim/evidence/m4_analysis_replay.json) |
| Chuyến quay minh họa M4 | `20261209_185649`, không nằm trong ba lần M5 |

`docs/M5/doi_chieu.py` đọc ULog độc lập, không gọi bộ chấm của nhóm. Kết quả danh định in theo thứ tự Bảng 11.2 rồi 11.3, bỏ cột mã giờ. Các ca lỗi lần lượt in độ cao, thời gian rời Offboard, chạm sàn, ngắt động cơ và độ trôi.

`src/check_m5.py` phải trả mã 0. Riêng tiến trình con kiểm M4 trả 1 do thiếu dữ liệu ca `190313`; chương trình chỉ chấp nhận đúng ngoại lệ đã ghi.

**Không GPS nghĩa là không hợp nhất GNSS.** Gazebo vẫn phát `sensor_gps`, nhưng `fix_type=0`, `satellites_used=0`. `EKF2_HGT_REF=1` chỉ thể hiện ưu tiên; `EKF2_GPS_CTRL=0`, cờ GNSS và thị giác ngoài tắt ở cả hai pha. Khí áp và từ kế có tham gia. Vị trí chuẩn chỉ dùng sau bay.

</details>

[Chạy một lần mô phỏng mới](SITL.md) · [Nguồn hình và phim](NGUON.md) · [Về trang chính](../../../README.md)