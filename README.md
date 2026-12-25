# muse-worker

Bộ worker chạy độc lập cho các API Muse của Meta (`api.meta.ai/v1`): xếp việc vào hàng đợi SQLite, worker chạy ngầm gửi đi, chờ và tải kết quả về máy. **Mỗi việc gửi đi là tiền thật**, trừ vào tài khoản Model API của bạn.

| Loại | Việc | Model mặc định | Giá (25/12/2026) |
|---|---|---|---|
| `video` | tạo video, nhận ảnh/video/tiếng mẫu | muse-video-2.0 | 0,08 USD/giây |
| `anh` | tạo ảnh; có `images` là sửa ảnh | muse-image-2.0 | 0,01 USD/ảnh |
| `nghe` | giọng nói thành chữ, tối đa 10 phút/file | muse-voice-transcribe-1.0 | 0,18 USD/giờ |
| `van_ban` | viết, trả lời bằng chữ | muse-spark-1.3 | theo token |
| `dang` | đăng chữ, ảnh, video lên kênh Facebook | | miễn phí |
| `tach` | tách vật thể khỏi ảnh/video (lưu mặt nạ thô) | sam-3.1 | 0,0025 USD/ảnh; 0,0002 USD/khung video, tối thiểu 50 khung |

Chưa có Realtime Voice.

## Cài đặt

Cần Python 3.11+ và `ffprobe` (đi kèm FFmpeg; dùng để đo độ dài âm thanh, video).

```
pip install -e .
```

Chép `.env.example` thành `.env` và điền `MODEL_API_KEY`. `.env` đã nằm trong `.gitignore`. Biến môi trường có sẵn trong hệ thống được ưu tiên hơn `.env`. Chạy lệnh ở đúng thư mục chứa `.env`. Sửa `.env` xong thì tắt rồi bật lại worker.

## Dùng

```
muse-worker them video vi_du/video.json --xem    # chỉ kiểm tra và báo giá
muse-worker them video vi_du/video.json          # xếp việc
muse-worker bat                                  # bật tất cả worker chạy ngầm (hoặc: bat video anh)
muse-worker xem                                  # tình trạng, tiền đã chi; xem <mã> để xem một việc
muse-worker tat
muse-worker lai <mã>                             # gửi lại việc hỏng
muse-worker huy <mã>                             # bỏ việc chưa gửi
```

File JSON là đúng nội dung (body) của API Meta. `image_url`, `audio_url`, `video_url` có thể là đường dẫn trên máy, tính từ thư mục chứa file JSON; worker tự chuyển hoặc tải lên. Riêng `nghe` ghi file vào `audio`. Kết quả nằm ở `du_lieu/ket_qua/`.

## Giao diện web

```
muse-worker web                                     # rồi mở http://127.0.0.1:8787, đổi cổng bằng --port
```

Với Docker thì giao diện bật sẵn cùng `docker compose up -d`, đổi cổng bằng `MUSE_WEB_PORT` trong `.env`.

- **Chat** với Muse, nhớ cả cuộc đang mở. Cuộc chat lưu trong trình duyệt; mỗi tin gửi lại cả đoạn trước nên cuộc càng dài càng tốn.
- **Video, Ảnh, Nghe, Tách vật thể:** chọn file, xem giá tối đa trước khi gửi, xem và tải kết quả, hủy hoặc gửi lại việc.
- Mọi việc vẫn đi qua hàng đợi, nên worker phải đang bật và trần tiền mỗi ngày vẫn có hiệu lực.
- Chỉ mở được trên chính máy này. Giao diện **không có mật khẩu**, đừng đưa cổng này ra mạng ngoài.

## Kênh Facebook

Thêm kênh ở mục **Kênh** trên giao diện: ID trang, mã truy cập, cách trả lời, thông tin cho Muse, giới hạn mỗi ngày. Mỗi trang là một kênh, thêm được nhiều kênh.

**Mã truy cập** lấy từ ứng dụng của bạn trên https://developers.facebook.com. Dán mã của trang hoặc mã người dùng đều được, mã người dùng được đổi sang mã của trang. Quyền cần có:

| Việc | Quyền |
|---|---|
| Đăng bài | `pages_manage_posts`, `pages_read_engagement`, `pages_show_list` |
| Trả lời tin nhắn | `pages_messaging`, `pages_manage_metadata`, `pages_read_engagement` |
| Trả lời bình luận | `pages_manage_engagement`, `pages_read_user_content`, `pages_read_engagement` |

Muốn đọc và trả lời **khách không có vai trò trong ứng dụng**, Meta yêu cầu quyền nâng cao (Advanced Access) qua xét duyệt ứng dụng.

**Đăng bài** (mục Đăng Facebook, hoặc nút "Đăng Facebook" dưới ảnh, video vừa tạo): mặc định là chưa công khai. Không tốn tiền Muse.

**Trả lời khách** (mục Trả lời) có ba chế độ, đặt riêng cho tin nhắn và bình luận:

- *Tắt.*
- *Muse soạn, tôi duyệt rồi mới gửi:* xem, sửa rồi bấm Gửi.
- *Tự gửi:* có câu báo trả lời tự động ở đầu mỗi cuộc, theo quy định của Meta.

Cách hoạt động:

- Mỗi phút hỏi Facebook một lần, không cần địa chỉ mạng công khai. Chỉ trả lời tin đến sau lúc bật và trong 24 giờ.
- Muse chỉ dùng thông tin ghi trong kênh. Thiếu thông tin, khiếu nại hay đòi hoàn tiền thì chuyển sang "cần người trả lời".
- Mỗi tin chỉ trả lời một lần. Mỗi khách tối đa 10 câu một ngày.
- Mỗi câu soạn là một việc `van_ban`, tính tiền và chịu trần ngày như bình thường. Cần bật cả hai worker `van_ban` và `tra_loi`.
- Nội dung tin của khách được gửi cho API Muse để soạn. Mã truy cập và tin của khách lưu dạng thường trong `kenh.db`, `jobs.db`, `ket_qua/` trên máy này; danh sách trả lời tự xóa sau 30 ngày, các việc `van_ban` thì không.

## Chạy bằng Docker

Không cần cài Python hay FFmpeg. Chép `.env.example` thành `.env`, điền khóa, rồi:

```
docker compose up -d --build                                    # bật tất cả worker và giao diện (hoặc: up -d --build web van_ban)
docker compose run --rm muse them anh /viec/vi_du_anh.json --xem   # chỉ báo giá
docker compose run --rm muse them anh /viec/vi_du_anh.json
docker compose run --rm muse xem
docker compose logs -f video
docker compose stop                                             # tắt, làm nốt việc đang gửi
```

**Mỗi project một môi trường độc lập:** chép (hoặc clone) kho này vào project, đặt `COMPOSE_PROJECT_NAME` khác nhau trong `.env`. Container, mạng, hàng đợi, khóa, trần tiền, thư mục `viec/` và `ket_qua/` đều tách riêng. Cổng giao diện chỉ mở trên máy này; mỗi project đặt một `MUSE_WEB_PORT` khác nhau. Hai project dùng chung một khóa thì vẫn chung giới hạn tốc độ của Meta.

- Để file JSON và ảnh, video, tiếng trong thư mục `viec/`; trong JSON ghi đường dẫn tính từ file đó (`"image_url": "anh.png"`). Container không thấy file nằm ngoài `viec/`.
- Kết quả nằm trong `ket_qua/`. Hàng đợi nằm trong volume `kho`: `docker compose down` vẫn giữ, `down -v` thì **mất hàng đợi và lịch sử**.
- Trong Docker dùng `up` và `stop` thay cho `bat` và `tat`.
- Worker tự chạy lại khi Docker khởi động lại. Đổi `.env` thì chạy lại `docker compose up -d`.
- Hàng đợi này tách khỏi hàng đợi khi chạy trực tiếp bằng Python, trần tiền mỗi ngày cũng tính riêng. Chỉ nên dùng một cách.

## Tránh mất tiền oan

- Mất mạng lúc gửi video: worker dò danh sách video trên Meta, không gửi lần hai. Không chắc thì để trạng thái `nghi vấn`; muốn gửi lại phải thêm `--chac`.
- Chỉ tự gửi lại khi Meta báo quá tải (429, 503) hoặc chưa nối được tới Meta.
- Trần `MUSE_TRAN_NGAY` (mặc định 3 USD/ngày) tính theo giá ước tính trong bảng trên.
- Chạy trực tiếp bằng Python thì khởi động lại máy phải chạy `bat` lại.

## Sửa và mở rộng

Xem [docs/kien-truc.md](docs/kien-truc.md): mỗi file làm gì, sửa gì ở đâu, cách thêm một API mới.

## Chạy thử

Dùng máy chủ Meta giả, không tốn tiền:

```
pip install -e ".[dev]"
pytest
ruff check .
```
