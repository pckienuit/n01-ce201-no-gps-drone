# Nguồn hình và video

[Slide PDF](N01_M5_BAO_VE.pdf) · [Các bản trình chiếu](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/tag/m5-v1.1) · [Hướng dẫn](HUONG_DAN.md)

## Hai video của cùng một chuyến mô phỏng

Cả hai dùng chuyến M4 `20261209_185649`, không thuộc ba lần đo M5. Không có chuyến bay thật hoặc thử nghiệm mới ở bản cập nhật slide.

- [Bản gốc đi kèm báo cáo](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.0/N01_M5_DEMO_SITL.mp4): quay giao diện Gazebo, thêm lời và chú thích. [Phụ đề bản gốc](N01_M5_DEMO_SITL.srt).
- [Bản nhiều góc nhìn trong slide](https://github.com/pckienuit/n01-ce201-no-gps-drone/releases/download/m5-v1.1/N01_Demo_M4_DaGoc.mp4): 6 giây đầu trích hình quay đã cắt giao diện. Từ giây 13,7, vị trí và tư thế của drone được dựng lại theo ULog, không phải hình từ camera bổ sung. Trang 32 dùng đoạn 00:58–01:20 không tiếng. Trang 48 có bản đầy đủ.

## Tài liệu

- [GPS Accuracy](https://www.gps.gov/gps-accuracy): tín hiệu vệ tinh trong nhà và phản xạ từ tường. Hai cảnh mở đầu so sánh nguyên lý, không phải hai chuyến đo độ chính xác.
- [PX4 v1.16: EKF2](https://docs.px4.io/v1.16/en/advanced_config/tuning_the_ecl_ekf) và [Optical Flow](https://docs.px4.io/v1.16/en/sensor/optical_flow).
- [Báo cáo và tài liệu tham khảo](N01_M5_BAO_CAO.pdf).

## Ghi công

Mẫu CE-UIT kế thừa bộ M5 của nhóm, [Khoa Kỹ thuật Máy tính, Phụ lục 6](https://fce.uit.edu.vn/quy-dinh-bieu-mau/). Hình minh họa, góc quay tái dựng và đồ thị làm cho N01. Mô hình từ `sim/assets/n01_gz_assets.tar.zst`, [PX4 Gazebo Models](https://github.com/PX4/PX4-gazebo-models/tree/e05f4312d3f28aa621157610584a4870406cb6d3), X500 của Rudis Laboratories. Bản nhiều góc nhìn giữ nguyên phần thuyết minh của video gốc, không thêm nhạc. Thuyết minh tổng hợp bằng Piper `vi_VN-vais1000-medium` (nguồn [mô hình](https://huggingface.co/rhasspy/piper-voices/tree/main/vi/vi_VN/vais1000/medium), [VAIS-1000](https://ieee-dataport.org/documents/vais-1000-vietnamese-speech-synthesis-corpus), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).

### BSD 3-Clause License

Copyright (c) 2022, Rudis Laboratories
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
