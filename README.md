# Phát triển thuật toán bay không GPS cho Drone

**N01 · CE201 · UIT · HK1 2026–2027**

Phan Chí Kiên (23520804) và Hồ Nhật Khanh (23520716). GVHD: ThS. Nguyễn Duy Xuân Bách.

[**Báo cáo M5 (72 trang)**](https://github.com/pckienuit/n01-ce201-no-gps-drone/blob/m5-v1.0/docs/M5/release/N01_M5_BAO_CAO.pdf) · [Slide PDF](https://github.com/pckienuit/n01-ce201-no-gps-drone/blob/m5-v1.0/docs/M5/release/N01_M5_BAO_VE.pdf) · [PowerPoint](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/N01_M5_BAO_VE.pptx) · [Video 1:59](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/N01_M5_DEMO_SITL.mp4) · [Bản phát hành m5-v1.0](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/tag/m5-v1.0)

Trong mô phỏng PX4 và Gazebo, drone giữ vị trí 30 giây ở độ cao đặt 1,20 m rồi bay theo bốn cạnh lệnh 2 m. Nhóm viết chương trình điều phối, kiểm tra điều kiện bay và đo sai lệch bằng vị trí chuẩn của Gazebo sau chuyến bay. PX4 cung cấp EKF2 và bộ điều khiển. **Chỉ có kết quả mô phỏng, chưa thử trên bàn hay bay thật.**

## Kiểm tra nhanh từ dữ liệu đã công bố

Tải [mã nguồn](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/N01_M5_SOURCE.zip) và [log gốc](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/N01_M5_LOGS.zip) vào cùng một thư mục trống. Có thể đối chiếu từng tệp bằng [SHA-256](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/SHA256SUMS). Dùng hai ZIP có tên như dưới đây, không cần tải thêm gói mã tự sinh của GitHub.

```bash
unzip -n N01_M5_SOURCE.zip
unzip -n N01_M5_LOGS.zip
python3.12 -m venv .venv
.venv/bin/python -m pip install numpy==2.5.4 pyulog==1.3.0
.venv/bin/python src/check_m5.py
.venv/bin/python docs/M5/doi_chieu.py .
```

Nếu đã clone đúng tag `m5-v1.0`, chỉ cần giải nén `N01_M5_LOGS.zip` tại gốc **bản clone mới** rồi chạy từ bước tạo `.venv`. Không trộn log công bố với dữ liệu tự chạy. Phép kiểm không gọi MAVSDK, không kết nối bộ điều khiển bay và không cần mạng sau khi cài thư viện.

## Đọc báo cáo

Đọc mục 1.5 (phần nhóm thực hiện), mục 6.6 (quy tắc bù điểm đặt), Bảng 11.2, 11.3 và 12.1 của báo cáo. Chương 9 là nguyên mẫu M3, Chương 10 là đợt kiểm chứng M4. Các số đo theo tâm lệnh không đồng nhất với độ trôi kể từ đầu pha. Mục 11.5 giải thích vì sao ba lần hoàn thành ngày 26/12 không tương đương tỷ lệ thành công chung.

**“Không GPS” ở đây là không hợp nhất GNSS.** Trong ba lần M5 danh định, Gazebo vẫn phát `sensor_gps` nhưng không có định vị hợp lệ (`fix_type=0`, `satellites_used=0`). `EKF2_HGT_REF=1` chỉ định ưu tiên GPS, không phải trạng thái hợp nhất. `EKF2_GPS_CTRL=0`, cờ GNSS và thị giác ngoài tắt trong hai pha. Khí áp và từ kế hỗ trợ độ cao và hướng. Vị trí chuẩn chỉ dùng sau bay.

## 1. Xem kết quả không cần chạy mô phỏng

- `sim/evidence/m5_trials_summary.json`: ba lần danh định 085532, 090405, 090909 UTC ngày 26/12. Mỗi lần đủ 30 s mô phỏng trong dải cao GT 1,00–1,50 m, lệch tâm lệnh lớn nhất của cả ba 0,207 m. Bốn đỉnh mỗi lần trong ngưỡng nhóm đề xuất 0,50 m; cạnh đo được 1,9151–1,9605 m. Không suy ra độ tin cậy chung hay dung sai đã được duyệt.
- `sim/evidence/m5_faults/analysis.json`: ba lần gây lỗi riêng, cả ba hủy nhiệm vụ. Mất OF ghi `DESCEND` (12), không phải `AUTO_LAND` (18); mất range và mất liên kết ghi 18. Trôi ngang khi mất OF 0,496 m từ lúc gây lỗi. G1 chưa xác nhận hoàn tất; chưa bench hoặc bay thật.
- `sim/evidence/m4_analysis_replay.json`: 17 lần M4, trong đó #16 chỉ có CSV dở. Giữ nguyên tên thư mục `m4_flight_logs` của runner cho cả ba ca M5 danh định. Chọn lô bằng manifest, không đếm số tệp. `sim/evidence/m5_faults/` là một thư mục kết quả riêng biệt, giữ tên tệp `m4_manifest.json` từ runner.
- `N01_M5_DEMO_SITL.mp4` đi kèm báo cáo: bản ghi GUI **M4** `20261209_185649`, không phải ba lần M5 headless. Thuyết minh tổng hợp bằng Piper `vi_VN-vais1000-medium` (nguồn [mô hình](https://huggingface.co/rhasspy/piper-voices/tree/main/vi/vi_VN/vais1000/medium), [VAIS-1000](https://ieee-dataport.org/documents/vais-1000-vietnamese-speech-synthesis-corpus), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). Không có nhạc. Chỉ thêm lời đọc và chú thích, không dựng quỹ đạo thay cho video.

## 2. Cách đọc kết quả kiểm thử

Lệnh thứ hai, `docs/M5/doi_chieu.py`, kiểm chéo từ ULog mà không gọi bộ đánh giá của nhóm. Bước này đọc ba lần danh định, ba lần lỗi và chuyến GUI 185649. Các cột số in cho từng lần danh định theo thứ tự Bảng 11.2 rồi 11.3, không gồm mã giờ. Các mốc thử lỗi theo thứ tự AGL, rời Offboard, chạm sàn, disarm và độ trôi. Không cộng các lần đọc lại vào số chuyến bay.

Không cần MAVSDK cho bước đọc log. `src/check_m5.py` chạy 3 self-check, 14 kiểm thử hồi quy, kiểm lại ba lần danh định, ba lần lỗi, 17 mục M4 và đối chiếu với JSON lưu. `check_m5.py` phải trả mã 0; chương trình con M4 trả 1 do thiếu tệp ca 190313, chỉ chấp nhận đúng ngoại lệ đã ghi. Dữ liệu đầu vào chỉ đọc. Kết quả không phải chứng nhận đủ điều kiện bay thật.

Nếu máy đã có đúng ảnh Docker, có thể chạy không mạng:

```bash
docker run --rm --network none -v "$PWD:/workspace:ro" -w /workspace n01-px4-sitl:v1.16.0 python src/check_m5.py
```

## 3. Tạo một lần SITL mới (không bắt buộc để kiểm báo cáo)

Dùng Linux x86-64, Docker, Git, bash, tar, zstd và Python ≥3.11. Máy đã kiểm có UID/GID 1000, cấp container 6 CPU, 7 GiB RAM. Không chạy đồng thời nhiều runner. Dùng **bản giải nén mới chỉ có SOURCE** (manifest M4 lịch sử đặt ở gói LOGS), tách riêng dữ liệu gốc, không dùng FC, cổng thiết bị hoặc mạng host. Cần mạng nếu chưa có ảnh Docker và cây PX4. Ảnh đã kiểm có ID `sha256:2c93a5b99bbe456a631428885628f560712dfa7b68c6452b6b4ea55cabc9d779`. Dockerfile khóa bản Ubuntu, PX4 và MAVSDK nhưng các kho apt/pip có thể thay đổi. Ghi lại ID nếu tự dựng; không nhận là cùng môi trường chỉ vì cùng tên ảnh.

```bash
set -eu
export N01_PX4_SOURCE="$PWD/../px4-n01-fresh"
test ! -e "$N01_PX4_SOURCE"
git clone --branch v1.16.0 https://github.com/PX4/PX4-Autopilot.git "$N01_PX4_SOURCE"
test "$(git -C "$N01_PX4_SOURCE" rev-parse HEAD)" = 6ea3539157ca358c70a515878b77077af7d4611d
git -C "$N01_PX4_SOURCE" submodule update --init --recursive Tools/simulation/gz src/drivers/gps/devices src/lib/events/libevents src/lib/heatshrink/heatshrink src/modules/mavlink/mavlink src/modules/uxrce_dds_client/Micro-XRCE-DDS-Client
git -C "$N01_PX4_SOURCE" apply "$PWD/sim/m3_px4_flow_startup.patch"
bash sim/install_assets.sh "$N01_PX4_SOURCE"
docker image inspect n01-px4-sitl:v1.16.0 --format '{{.Id}}' || bash sim/sitl.sh image
bash sim/sitl.sh build
```

`sim/sitl.sh` chỉ được dùng ở đây cho `image`, `build` và qua runner bên dưới. Cây PX4 **riêng** vì runner tạo log và khởi tạo lại tham số SITL. Không dùng các nhánh thử cũ như `fault`, `hover`, `square` thay cho chương trình tích hợp. Nếu UID khác, kiểm lại ánh xạ quyền ghi trước khi chạy. Không tắt kiểm tra trước bay để ép chạy.

```bash
test ! -e sim/evidence/m4_manifest.json
N01_M4_CONFIG=src/m4_validation_config.json N01_M4_BATCH=repeat bash sim/m4_run.sh headless trial01
.venv/bin/python src/m4_analysis.py --manifest sim/evidence/m4_manifest.json --summary repeat.json
```

Tạo lại `.venv` theo phần kiểm tra nhanh nếu đang ở bản giải nén khác. `trial01` phải mới. Tên runner M4 là tên lịch sử. Với nhãn lô `repeat`, xem `by_batch`, không gán dữ liệu mới vào lô `m5-fixed-120`. Khi lỗi, lệnh đầu có thể trả khác 0; đọc console, kiểm container đã dừng, giữ lần thử và vẫn phân tích manifest. Nếu mất mốc, không suy đủ 30 s. Kiểm log sau đóng ở `$N01_PX4_SOURCE/build/px4_sitl_default/rootfs/log/` trước khi phân tích. Nếu bản sao ngắn, giữ cả hai và đối chiếu trên bản sao riêng. Không sửa tay ULog, JSON hay CSV gốc.

Gói này chỉ hỗ trợ luồng đề cập ở trên. Không dùng lệnh nhiệm vụ cũ trong `sitl.sh`. Khi chạy thử trên cây mới mà ảnh chưa có sẵn, bước dựng Docker có thể cần mạng. Thử lỗi và bay thật không thuộc các lệnh dựng lại danh định.

## 4. Đối chiếu thử lỗi và mã

`src/m5_fault_replay.py` chỉ đọc log. Hai bản vá tại `docs/M5/faults/` là mã thử nghiệm SITL riêng, không nằm trong nhiệm vụ danh định. `gazebo_sitl.patch` áp dụng cho GZBridge v1.16.0 trên **bản sao thứ hai**, `mission_sitl.patch` cho bản sao của `src/prototype_mission.py`. Chúng ghi mốc sau khoảng 5 s giữ ổn định và ngắt duy nhất một nguồn mô phỏng. Tệp `case_flow`, `case_range`, `case_link` lưu lựa chọn của từng phép thử; runner chẩn đoán lấy bản sao tương ứng tên `sim/fault_kind`. Mỗi lần dùng container mới. Bản vá không dùng trên thiết bị thật. Tệp thực thi thử lỗi có SHA-256 bắt đầu bằng `e749d41972a3df80`, không phải `012f8771e1ac3183` của ba lần danh định. Chỉ số thời gian lấy từ trạng thái PX4, không lấy từ ACK của ứng dụng. Ca range có bản `.closed.ulg` bổ sung 12.199 byte; chương trình kiểm quan hệ tiền tố trước khi đọc.

`src/prototype_mission.py` điều phối; `src/evaluate_logs.py` ghép pha; `src/m4_analysis.py` kiểm mốc, điều kiện nguồn, sai lệch theo tâm lệnh; `src/check_m5.py` kiểm toàn bộ bằng dữ liệu lưu. Mã nguồn này mới hơn [tag M3](https://github.com/pckienuit/n01-ce201-no-gps-drone/tree/m3-v1.0). Gói log đủ cho kiểm thử nêu trên; không kèm video thô, cây PX4, ảnh Docker, email hoặc tài liệu riêng.
