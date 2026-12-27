# Phát triển thuật toán bay không GPS cho Drone

**N01 · CE201 · UIT** &nbsp; | &nbsp; PX4 v1.16.0 · Gazebo Harmonic · **Chỉ mô phỏng, chưa bay thật**

[**Xem 48 slide**](docs/M5/release/N01_M5_BAO_VE.pdf) · [**Tải bản chiếu Full HD**](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.1/N01_M5_BAO_VE.html) · [PowerPoint](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.1/N01_M5_BAO_VE.pptx) · [Báo cáo](docs/M5/release/N01_M5_BAO_CAO.pdf)

N01 lập trình cho drone giữ vị trí 30 giây rồi bay qua bốn đỉnh của hình vuông mục tiêu 2 × 2 m. PX4 dùng dữ liệu quán tính, luồng quang học và khoảng cách tới sàn để ước lượng vị trí và điều khiển. Nhóm giám sát chuyến bay và đo sai lệch.

<a href="https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.1/N01_Demo_M4_DaGoc.mp4"><img src="docs/M5/release/figures/demo_m4.jpg" width="560" alt="Drone rẽ ở góc vuông trong mô phỏng M4. Bấm để tải phim."></a>

[**Tải demo 1:59**](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.1/N01_Demo_M4_DaGoc.mp4) (dựng lại từ log M4) · [Tất cả bản trình chiếu](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/tag/m5-v1.1) · [Cách mở slide](docs/M5/release/HUONG_DAN.md)

## Kết quả M5

| Phép thử | Kết quả |
|---|---|
| Giữ vị trí | Cả 3 lần đủ 30 giây. Lệch tâm lớn nhất **20,7 cm**. |
| Bay hình vuông | 12/12 lượt đến đỉnh trong ngưỡng đề xuất 0,50 m. Cạnh đo được **1,9151–1,9605 m**. |
| Mất tín hiệu | Cả 3 nhiệm vụ đều bị hủy. Khi mất luồng quang, drone trôi ngang gần 0,50 m. |

[**Kiểm lại số liệu trong 5 bước**](docs/M5/release/HUONG_DAN.md#kiem-log) · [Chạy mô phỏng mới](docs/M5/release/SITL.md) · [Mã và log gốc](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/tag/m5-v1.0)

---

Phan Chí Kiên (23520804) · Hồ Nhật Khanh (23520716) &nbsp; | &nbsp; GVHD: ThS. Nguyễn Duy Xuân Bách · HK1 2026–2027
