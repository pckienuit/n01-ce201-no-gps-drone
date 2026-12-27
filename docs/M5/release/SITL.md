# Chạy thử một chuyến mới trong mô phỏng

[Trang chính](../../../README.md) · [Chỉ muốn kiểm lại số liệu? Đọc log thay vì dựng PX4](HUONG_DAN.md#kiem-log)

> [!WARNING]
> Chỉ dùng cho PX4 SITL trên Linux x86-64. Không nối bộ điều khiển bay thật, thiết bị nối tiếp hay mạng host. Không dùng bản sao đang chứa log gốc.

## 1. Chuẩn bị thư mục riêng

Tải [N01_M5_SOURCE.zip](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/N01_M5_SOURCE.zip) vào **thư mục mới**. Không giải nén `N01_M5_LOGS.zip` ở đây. Mở Bash tại thư mục vừa tạo.

Cần Git, Docker, Bash, `unzip`, `tar`, `zstd`, `flock`, Python 3.12 và `uv`. Máy đã kiểm dùng UID/GID 1000 và cấp 6 CPU, 7 GiB RAM cho container. Kiểm quyền ghi nếu UID khác.

```bash
unzip -qn N01_M5_SOURCE.zip
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python numpy==2.5.4 pyulog==1.3.0
```

**Kiểm tra:** có `sim/sitl.sh`, `src/m4_validation_config.json` và chưa có `sim/evidence/m4_manifest.json`.

## 2. Tải đúng phiên bản PX4

Dùng cùng cửa sổ Bash cho các bước sau. Cần mạng để tải PX4 và các mô-đun phụ. Nếu `px4-n01-fresh` đã có, **dừng và chọn tên mới**.

```bash
export N01_PX4_SOURCE="$PWD/../px4-n01-fresh"
test ! -e "$N01_PX4_SOURCE" && \
  git clone --branch v1.16.0 https://github.com/PX4/PX4-Autopilot.git "$N01_PX4_SOURCE"
git -C "$N01_PX4_SOURCE" rev-parse HEAD
```

**Chỉ tiếp tục khi** đây là bản vừa clone và commit đúng `6ea3539157ca358c70a515878b77077af7d4611d`.

## 3. Chuẩn bị mô hình và môi trường Gazebo

```bash
git -C "$N01_PX4_SOURCE" submodule update --init --recursive \
  Tools/simulation/gz \
  src/drivers/gps/devices \
  src/lib/events/libevents \
  src/lib/heatshrink/heatshrink \
  src/modules/mavlink/mavlink \
  src/modules/uxrce_dds_client/Micro-XRCE-DDS-Client
```

Sau khi tải đủ mô-đun, áp dụng bản vá khởi động và cài mô hình:

```bash
git -C "$N01_PX4_SOURCE" apply "$PWD/sim/m3_px4_flow_startup.patch" && \
  bash sim/install_assets.sh "$N01_PX4_SOURCE"
```

**Kiểm tra:** có `Tools/simulation/gz/worlds/indoor_flow.sdf` trong cây PX4. Nếu lệnh báo `asset archive hash mismatch`, dừng và kiểm lại tệp nguồn.

## 4. Dựng PX4 trong Docker

```bash
docker image inspect n01-px4-sitl:v1.16.0 --format '{{.Id}}' || bash sim/sitl.sh image
bash sim/sitl.sh build
```

**Kiểm tra:** có tệp thực thi `build/px4_sitl_default/bin/px4` trong cây PX4.

<details>
<summary>Đối chiếu môi trường đã dùng cho báo cáo</summary>

ID ảnh Docker đã kiểm: `sha256:2c93a5b99bbe456a631428885628f560712dfa7b68c6452b6b4ea55cabc9d779`.

Dockerfile khóa Ubuntu, PX4 và MAVSDK. Các kho apt/pip có thể thay đổi. Nếu tự dựng, ghi lại ID mới; trùng tên ảnh không đồng nghĩa môi trường giống hệt.

</details>

## 5. Chạy một nhiệm vụ không giao diện

Dùng nhãn mới, ví dụ `trial01`. Không chạy hai lượt cùng lúc. Chương trình khởi tạo lại tham số SITL trên cây PX4 riêng, kiểm tra EKF rồi mới chạy nhiệm vụ.

```bash
test ! -e sim/evidence/m4_manifest.json && \
  N01_M4_CONFIG=src/m4_validation_config.json N01_M4_BATCH=repeat \
  bash sim/m4_run.sh headless trial01
```

**Kiểm tra:** xem dòng `LABEL=trial01`, các mã `gate`, `mission` và lý do hủy nếu có. Nếu lệnh không chạy, kiểm tra lại bước 1. Không xóa manifest để chạy tiếp.

`N01_M5_SOURCE.zip` không có ba tệp Python cho các lệnh cũ `hover`, `square`, `fault`. Mã của chúng chỉ có trong bản clone Git. Để chạy M5, dùng `sim/m4_run.sh` như trên và giữ nguyên kiểm tra trước bay.

## 6. Đọc kết quả

Khi đã có manifest và chương trình dừng, phân tích cả lần thành công lẫn lần bị hủy:

```bash
.venv/bin/python src/m4_analysis.py \
  --manifest sim/evidence/m4_manifest.json \
  --summary repeat.json
```

Xem `by_batch.repeat` trong `repeat.json`. Không gộp lượt mới vào lô `m5-fixed-120` của báo cáo.

Nếu thiếu mốc giờ, không kết luận giữ đủ 30 s. Nếu log bị cắt, giữ bản ngắn và đối chiếu với bản đã đóng tại `$N01_PX4_SOURCE/build/px4_sitl_default/rootfs/log/`. Không chỉnh sửa ULog, JSON hoặc CSV gốc.

<details>
<summary>Vì sao có tên M4 trong dữ liệu M5?</summary>

M5 dùng lại trình chạy và thư mục `m4_flight_logs`. Phân biệt các đợt bằng manifest, không đếm số tệp trong thư mục.

| Tác vụ | Mã |
|---|---|
| Điều phối nhiệm vụ | [prototype_mission.py](../../../src/prototype_mission.py) |
| Ghép pha bay | [evaluate_logs.py](../../../src/evaluate_logs.py) |
| Kiểm thời gian, cảm biến và sai lệch tâm lệnh | [m4_analysis.py](../../../src/m4_analysis.py) |
| Kiểm lại dữ liệu công bố | [check_m5.py](../../../src/check_m5.py) |

</details>

<details>
<summary>Phân biệt cấu hình thử lỗi và cấu hình danh định</summary>

[Chương trình đọc lại thử lỗi](../../../src/m5_fault_replay.py) chỉ đọc log. Không dùng các [bản vá thử lỗi](../faults/) cho nhiệm vụ danh định hoặc thiết bị thật.

- `gazebo_sitl.patch` dùng cho bản sao thứ hai của GZBridge v1.16.0. `mission_sitl.patch` dùng cho bản sao của `src/prototype_mission.py`.
- Các tệp `case_flow`, `case_range`, `case_link` lưu lựa chọn từng phép thử. Trình chạy chẩn đoán dùng tên `sim/fault_kind`, mỗi lần một container mới. Sau khoảng 5 s giữ ổn định, chỉ một nguồn bị ngắt.
- Mã SHA-256 của tệp thực thi thử lỗi bắt đầu bằng `e749d41972a3df80`; bản danh định bắt đầu bằng `012f8771e1ac3183`.
- Thời gian phản ứng tính từ trạng thái PX4, không lấy từ ACK của ứng dụng. Bản `.closed.ulg` của ca mất cảm biến tầm có thêm 12.199 byte. Công cụ đối chiếu tiền tố trước khi đọc.

</details>
