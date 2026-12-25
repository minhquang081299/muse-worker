# muse-worker

Bộ worker chạy độc lập cho các API Muse của Meta (`api.meta.ai/v1`): xếp việc vào hàng đợi SQLite, worker chạy ngầm gửi đi, chờ và tải kết quả về máy. **Mỗi việc gửi đi là tiền thật**, trừ vào tài khoản Model API của bạn.

| Loại | Việc | Model mặc định | Giá (25/12/2026) |
|---|---|---|---|
| `video` | tạo video, nhận ảnh/video/tiếng mẫu | muse-video-2.0 | 0,08 USD/giây |
| `anh` | tạo ảnh; có `images` là sửa ảnh | muse-image-2.0 | 0,01 USD/ảnh |
| `nghe` | giọng nói thành chữ, tối đa 10 phút/file | muse-voice-transcribe-1.0 | 0,18 USD/giờ |
| `van_ban` | viết, trả lời bằng chữ | muse-spark-1.3 | theo token |
| `tach` | tách vật thể khỏi ảnh/video (lưu mặt nạ thô) | sam-3.1 | 0,0025 USD/ảnh; 0,0002 USD/khung video, tối thiểu 50 khung |

Chưa có Realtime Voice.

## Cài đặt

Cần Python 3.11+ và `ffprobe` (đi kèm FFmpeg; dùng để đo độ dài âm thanh, video).

```
pip install -r requirements.txt
```

Chép `.env.example` thành `.env` và điền `MODEL_API_KEY`. `.env` đã nằm trong `.gitignore`. Biến môi trường có sẵn trong hệ thống được ưu tiên hơn `.env`. Sửa `.env` xong thì tắt rồi bật lại worker.

## Dùng

```
python muse.py them video vi_du/video.json --xem    # chỉ kiểm tra và báo giá
python muse.py them video vi_du/video.json          # xếp việc
python muse.py bat                                  # bật tất cả worker chạy ngầm (hoặc: bat video anh)
python muse.py xem                                  # tình trạng, tiền đã chi; xem <mã> để xem một việc
python muse.py tat
python muse.py lai <mã>                             # gửi lại việc hỏng
python muse.py huy <mã>                             # bỏ việc chưa gửi
```

File JSON là đúng nội dung (body) của API Meta. `image_url`, `audio_url`, `video_url` có thể là đường dẫn trên máy, tính từ thư mục chứa file JSON; worker tự chuyển hoặc tải lên. Riêng `nghe` ghi file vào `audio`. Kết quả nằm ở `du_lieu/ket_qua/`.

## Chạy bằng Docker

Không cần cài Python hay FFmpeg. Chép `.env.example` thành `.env`, điền khóa, rồi:

```
docker compose up -d --build                                    # bật cả 5 worker (hoặc: up -d --build video anh)
docker compose run --rm muse them anh /viec/vi_du_anh.json --xem   # chỉ báo giá
docker compose run --rm muse them anh /viec/vi_du_anh.json
docker compose run --rm muse xem
docker compose logs -f video
docker compose stop                                             # tắt, làm nốt việc đang gửi
```

**Mỗi project một môi trường độc lập:** chép (hoặc clone) kho này vào project, đặt `COMPOSE_PROJECT_NAME` khác nhau trong `.env`. Container, mạng, hàng đợi, khóa, trần tiền, thư mục `viec/` và `ket_qua/` đều tách riêng, không mở cổng nào ra ngoài. Hai project dùng chung một khóa thì vẫn chung giới hạn tốc độ của Meta.

- Để file JSON và ảnh, video, tiếng trong thư mục `viec/`; trong JSON ghi đường dẫn tính từ file đó (`"image_url": "anh.png"`). Container không thấy file nằm ngoài `viec/`.
- Kết quả nằm trong `ket_qua/`. Hàng đợi nằm trong volume `kho`: `docker compose down` vẫn giữ, `down -v` thì **mất hàng đợi và lịch sử**.
- Trong Docker dùng `up` và `stop` thay cho `bat` và `tat`.
- Worker tự chạy lại khi Docker khởi động lại. Đổi `.env` thì chạy lại `docker compose up -d`.
- Hàng đợi này tách khỏi hàng đợi khi chạy trực tiếp bằng Python, trần tiền mỗi ngày cũng tính riêng. Chỉ nên dùng một cách.

## Tránh mất tiền oan

- Mất mạng lúc gửi video: worker dò danh sách video trên Meta, không gửi lần hai. Không chắc thì để `nghi_van`; muốn gửi lại phải thêm `--chac`.
- Chỉ tự gửi lại khi Meta báo quá tải (429, 503) hoặc chưa nối được tới Meta.
- Trần `MUSE_TRAN_NGAY` (mặc định 3 USD/ngày) tính theo giá ước tính trong bảng trên.
- Chạy trực tiếp bằng Python thì khởi động lại máy phải chạy `bat` lại.

## Chạy thử

Dùng máy chủ Meta giả, không tốn tiền:

```
pip install pytest
python -m pytest tests
```
