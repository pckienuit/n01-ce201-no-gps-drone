# N01 SITL: PX4 v1.16.0 + Gazebo Harmonic

**M5, 26/12/2026:** [kiểm lại log](../docs/M5/release/HUONG_DAN.md#kiem-log) · [chạy SITL](../docs/M5/release/SITL.md) · [mã và log đã khóa](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/tag/m5-v1.0). Dữ liệu kiểm chứng chỉ thuộc mô phỏng. Chưa xác nhận hoàn tất G1; chưa thử phần cứng. Các lệnh M2 và M3 bên dưới là quy trình lịch sử, không dùng thay quy trình M5.

## Phạm vi

- PX4 commit `6ea3539157ca358c70a515878b77077af7d4611d`, model `gz_x500_flow` từ submodule Gazebo khóa theo release.
- Ubuntu 24.04 bên trong Docker; toolchain/Python của host giữ nguyên. Runtime đã kiểm: Python 3.12.3, Gazebo sim 8.15.0 (Harmonic), CMake 3.28.3, MAVSDK-Python khóa 3.17.4. Gazebo khác bản 8.11.0 N02 từng báo.
- Source/build/log PX4 ở `${HOME}/.local/share/n01-sitl/PX4-Autopilot`; đổi bằng `N01_PX4_SOURCE` nếu cần. Không nằm trong workspace tài liệu riêng tư.
- Container chạy non-root, không privileged, không mount serial/USB hoặc Docker socket, không host network. Runtime dùng mạng Docker internal `n01-sim`, MAVSDK ở cùng container.
- Chạy headless bằng Xvfb/Mesa software vì camera flow/range GPU lidar vẫn cần render dù không mở GUI. Chưa kiểm hiệu năng hoặc hình GUI.
- Chưa cài ArduPilot/ROS 2 và không khẳng định PX4 chạy được trên F405 thầy cấp.

## Lệnh thử mô-đun trước M4

> **Chỉ dành cho bản clone Git.** Ba lệnh `hover`, `square`, `fault` cần các tệp `src/mission_hover.py`, `src/mission_square.py` và `src/test_fault_injection.py`. Gói `N01_M5_SOURCE.zip` không chứa ba tệp này.

Nếu đang làm M5, dùng [hướng dẫn 6 bước](../docs/M5/release/SITL.md). Các lệnh dưới đây dùng riêng cho từng phép thử cũ, không chạy cả khối liên tiếp.

```bash
bash sim/sitl.sh image
bash sim/sitl.sh build
bash sim/sitl.sh start     # Chạy nền headless (nhẹ máy, phù hợp tự động hóa)
bash sim/sitl.sh gui       # Mở cửa sổ đồ họa 3D Gazebo trực tiếp trên Desktop
bash sim/sitl.sh hover     # Chạy nhiệm vụ bay giữ vị trí 30s
bash sim/sitl.sh square    # Chạy nhiệm vụ bay hình vuông 2x2m
bash sim/sitl.sh fault     # Chạy thử nghiệm tiêm lỗi Failsafe
bash sim/sitl.sh logs
bash sim/sitl.sh stop
```

`image` tải/cài dependency bên trong Docker; lần đầu cần mạng. `build` giới hạn 6 CPU/7 GiB RAM. `start` không arm và không gửi mission; cần đợi startup/estimator ổn định rồi chạy smoke. `smoke` đọc MAVSDK qua UDP 14540 và PX4 listener nội bộ, kiểm model 4021, disarmed, local valid, GPS/external vision fusion tắt, flow/range fusion active. Nó không chứng minh hover đạt KPI. Chỉ chạy một MAVSDK server dùng cổng 14540 tại một thời điểm.

Console detach bằng Ctrl+] để không dừng SITL. Không dùng Ctrl+C nếu chỉ muốn rời console. `stop` xóa container nhưng giữ source/build/log và mạng internal để tái dùng; không xóa evidence.

## Các tham số runtime được đặt rõ

- `EKF2_GPS_CTRL=0`, `EKF2_EV_CTRL=0`: không fuse GPS/external vision.
- `EKF2_OF_CTRL=1`: yêu cầu bật optical flow. Stock airframe 4021 chỉ tắt GPS, không đủ làm chứng cứ OF active.
- Range settings giữ default release ở bước setup; phải đọc giá trị và kiểm range aiding thực tế trước baseline bay.

Không hạ prearm checks, không giả `global_position_ok`, không dùng GT làm feedback. Cần kiểm riêng `sensor_optical_flow`, `distance_sensor`, `vehicle_local_position`, trạng thái aid source/fusion và timestamp. Drone trên mặt đất có thể chưa có range/flow đủ điều kiện; phải ghi đúng, không nhận absence hoặc quality thấp là pass.

## Evidence

- `evidence/docker-build.log`: build image ban đầu; `docker-mavsdk3-build.log` là layer pin MAVSDK cuối.
- `evidence/submodules.log`: tải các submodule cần cho SITL.
- `evidence/source-lock.json`: SHA nguồn/model đã kiểm; `runtime_verified=false` ở snapshot ban đầu.
- `evidence/px4-build.log`: build PX4 exit 0, gồm OpticalFlowSystem.
- `evidence/smoke-final.log`: kiểm MAVSDK + listener disarmed PASS; `sensors-disarmed.log` có mẫu flow quality 255, range khoảng 0,177 m, `cs_opt_flow=True`, `cs_rng_hgt=True` và OF `fused=True` tại lúc đo.
- `evidence/gazebo-gt-sample.txt`: mẫu dynamic pose GT độc lập; chưa đồng bộ frame/time hoặc tính KPI.
- `evidence/smoke-restart.log`: stop/start rồi kiểm lại đạt, không chỉ một lần boot.
- `evidence/environment-lock.json`: image ID cuối và hash evidence; `python-lock.txt`, `dpkg-lock.txt`, hai `setup-*.ulg`, `setup-params.bson` giữ cấu hình/log setup. Container đã dừng sau kiểm; khởi động lại bằng lệnh start ở trên.

## Lỗi setup đã xử lý và giới hạn

- MAVSDK 4.1.0 import được nhưng `System()` bị đổi API; pin 3.17.4 để giữ API gRPC đã dùng trong thiết kế. Package có cảnh báo đổi tên sang mavsdk-grpc; không nâng v4 tự động. Dockerfile giữ layer cài ban đầu để tận dụng cache rồi ghi đè pin ở layer cuối; môi trường runtime thực là 3.17.4.
- `xvfb-run` làm PID 1 đã chờ tín hiệu readiness không tiến; `docker run --init` giải quyết, đã quan sát PX4/Gazebo khởi động.
- Boot có cảnh báo thiếu ground control station; snapshot health `is_armable=false`, heading_good_for_control=false khi disarmed. Không hạ kiểm tra an toàn để ép arm. Baro/ekf missing data lúc đầu là cảnh báo startup, không chứng minh đã hết mọi lỗi prearm.
- Default world có sàn màu đồng nhất. Flow quality cao ở trạng thái đứng yên không chứng minh bám ảnh đúng khi chuyển động; cần sàn có vân và kiểm bằng GT trước mission/KPI.

Bước tiếp theo: sàn có vân và kiểm heading/GCS/prearm trước mission; sau đó thu GT đồng bộ và đo hover/square. G1 đầy đủ còn yêu cầu nominal và lỗi có log + GT. Không có kết quả bench/bay thật.

## M3 SITL prototype (28/11/2026)

Hai lần boot PX4 gốc (`6ea3539157ca358c70a515878b77077af7d4611d`) kẹt trước EKF gate. Mẫu flow đầu tiên có cửa sổ bắt đầu ở timestamp 0; `RingBuffer::pop_oldest` trả lại ô trống timestamp 0 vô hạn trên hàng đợi sensor. `sim/m3_px4_flow_startup.patch` chỉ bỏ qua ô trống; không đổi prearm, tham số EKF, hay đường đi của GT. Không áp patch vào firmware thiết bị thật.

Trên **bản sao riêng** của cây PX4 đã có world/model và bản build N01, đặt `N01_PX4_SOURCE` trỏ tới bản sao rồi chạy từ root workspace:

```bash
patch --directory "$N01_PX4_SOURCE" -p1 < sim/m3_px4_flow_startup.patch
# Kiểm hồi quy bằng lệnh ở đầu sim/px4_flow_buffer_check.cpp.
bash sim/sitl.sh build
bash sim/sitl.sh stop >/dev/null 2>&1 || true
bash sim/sitl.sh start
sleep 35
bash sim/ekf_gate.sh 150 && timeout 480 bash sim/sitl.sh proto
bash sim/sitl.sh stop >/dev/null 2>&1 || true
```

Giữ mọi log trước khi thử lại và đối chiếu `sim/evidence/m3_trials_summary.json` để phân biệt SHA gốc, hash binary đã vá và các run bị chặn/hủy. `proto_<run_id>.ulg` là bản mission sao chép sau DISARMED; logger có thể còn ghi đuôi postflight khi RTF thấp. Giữ nguyên bản này, lưu ULog đã đóng dưới tên `_finalized.ulg` và dùng bản đã đóng để kiểm độc lập. Lệnh replay: `src/evaluate_logs.py ULOG --mission prototype --phase-json JSON --telemetry-csv CSV`. Chạy `src/plot_m3_results.py` với Python trong image và mount workspace nếu thiếu `pyulog`/`matplotlib` trên host. Tái tạo chẩn đoán hình học từ ULog thô (đầu vào không bị sửa):

```bash
docker run --rm --network none -v "$PWD:/workspace:ro" -w /workspace \
  n01-px4-sitl:v1.16.0 /opt/n01-venv/bin/python src/m3_geometry_diagnostics.py
```

Đối chiếu kết quả với `sim/evidence/m3_geometry_diagnostics.json`, dùng `sim/evidence/m3_gui_capture.json` và các sidecar `proto_*.json` để kiểm ba lần thử có giao diện. Báo cáo M3 tách thống kê ba lần không giao diện khỏi lần quay video. Để kiểm lại PDF bằng `python3 docs/M3/verify_m3.py`, cần bản build XeLaTeX hiện hành, Poppler, FFprobe, image khóa và bộ minh chứng cục bộ (ULog, video, log mốc ghi và khung hình kiểm tra). Git không theo dõi các tệp nặng và ảnh kiểm tra này; chỉ clone mã nguồn không đủ để chạy toàn bộ QA.

## M4 và M5: dữ liệu và cách kiểm tra

- [Kết quả M4](evidence/m4_analysis_replay.json) giữ đủ 17 lần khởi chạy. Ca `20261209_190313` thiếu JSON và ULog, không được tính là đạt. Tệp `m4_manifest.json` ở thư mục gốc của `sim/evidence/` chỉ có sau khi giải nén gói log.
- M5 gồm hai lô riêng: [ba chuyến danh định](evidence/m5_manifest.json) và [ba lần gây lỗi](evidence/m5_faults/m4_manifest.json). Tên `m4_flight_logs` và `m4_run.sh` được giữ vì M5 dùng lại công cụ từ M4. Không xác định lô dựa trên tên thư mục.
- [Hướng dẫn M5](../docs/M5/release/HUONG_DAN.md#kiem-log) chỉ cách đọc lại log bằng `src/check_m5.py` và đối chiếu độc lập bằng `docs/M5/doi_chieu.py`. Hai bước đều không cần kết nối thiết bị. [Video](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/N01_M5_DEMO_SITL.mp4) là bản quay GUI M4 `20261209_185649`, không phải ba lần M5 không giao diện.
- Khi tạo lượt SITL mới, dùng bản mã riêng **chưa giải nén log**. `sim/m4_run.sh` bật `N01_SITL_ISOLATED=1` và không công bố UDP. Dùng `src/m4_validation_config.json` cho độ cao 1,20 m. `sim/install_assets.sh` kiểm SHA-256 trước khi cài 36 tệp world/model vào cây PX4 riêng.
- Chế độ GUI cần EGL. Nếu máy có nhiều GPU, chỉ đặt `N01_DRI_NODES` sau khi xác định đúng thiết bị render. `sim/m4_make_video.py` là công cụ dựng M4, cần băng hình thô riêng và tham số `--summary sim/evidence/m4_analysis_replay.json`; không dùng để tính KPI.
