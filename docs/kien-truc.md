# Kiến trúc

## Một việc đi qua đâu

```
muse-worker them  ->  jobs/<loại>.prepare()  ->  hàng đợi SQLite
                      kiểm tra, báo giá               |
                                                      v
                      jobs/<loại>.send/poll  <-  worker (mỗi loại một tiến trình)
                              |
                              v
                      client.py  ->  Meta  ->  ket_qua/<mã>_<loại>/
```

## Mỗi file một việc

| File trong `src/muse_worker/` | Nhiệm vụ | Sửa khi |
|---|---|---|
| `jobs/video.py`, `image.py`, `transcribe.py`, `responses.py` | từng API: kiểm tra, giá, gửi, lưu kết quả | Meta đổi giá, model hoặc trường dữ liệu |
| `jobs/base.py` | khuôn chung của một loại việc | hiếm |
| `jobs/__init__.py` | danh sách loại việc | thêm API mới |
| `worker.py` | vòng lặp, quyết định gửi lại hay dừng | đổi cách xử lý lỗi |
| `store.py` | hàng đợi, trạng thái, khóa việc, trần tiền | đổi dữ liệu lưu |
| `client.py` | gọi HTTP, giữ khóa API, phân loại lỗi mạng | đổi cách kết nối |
| `media.py` | file trên máy: đo độ dài, đổi sang dạng Meta nhận | thêm loại file |
| `config.py` | đọc `.env` và biến môi trường | thêm cấu hình |
| `cli.py`, `background.py` | các lệnh; bật worker chạy ngầm | thêm, sửa lệnh |
| `service.py`, `services.py` | khung tiến trình chạy ngầm; danh sách tiến trình | thêm một tiến trình mới |
| `database.py` | mở SQLite | hiếm |
| `jobs/post.py` | việc đăng bài | đổi cách đăng |
| `facebook/client.py` | các lệnh Graph API | Meta đổi API hoặc phiên bản |
| `facebook/store.py` | cấu hình kênh, hàng chờ trả lời | thêm mục cấu hình cho kênh |
| `facebook/replier.py` | đọc tin, nhờ Muse soạn, gửi | đổi cách trả lời khách |
| `web/channels.py` | thao tác kênh và trả lời của giao diện | thêm chức năng cho kênh |
| `web/api.py` | thao tác của giao diện, kiểm tra file | thêm chức năng cho giao diện |
| `web/server.py` | HTTP, chặn yêu cầu từ trang khác | hiếm |
| `web/static/` | trang web (HTML, CSS, JS thuần, không cần build) | sửa giao diện |
| `errors.py` | các loại lỗi | hiếm |

Ranh giới cần giữ:

- `worker.py` và `store.py` không biết gì về từng API. Không viết `if loại == "video"` ở đó.
- Chỉ `client.py` và `facebook/client.py` gọi mạng.
- Chỉ `store.py` và `facebook/store.py` viết SQL.
- Mã truy cập trang không được ra khỏi `facebook/`: không đưa vào giao diện, log hay nội dung việc.
- `facebook/replier.py` nhờ Muse soạn qua hàng đợi, không gọi thẳng, để trần tiền luôn có hiệu lực.

- `web/` không gửi gì tới Meta. Nó chỉ xếp việc vào hàng đợi như lệnh `them`.
- Trong `app.js`, chữ lấy từ người dùng hoặc từ Muse phải đi qua `textContent`, không dùng `innerHTML`.

## Trạng thái của một việc

```
queued -> sending -> done
             |-----> running ------> done | failed       (chỉ video)
             |-----> queued                              (chắc chắn Meta chưa nhận: gửi lại)
             |-----> failed                              (Meta từ chối)
             |-----> reconciling --> running | uncertain (mất dấu, video dò lại được)
             '-----> uncertain                           (mất dấu, loại khác)
```

## Quy tắc tiền

Meta không có cơ chế chống gửi trùng, nên lỗi khi gửi được chia ba loại trong `errors.py`:

| Lỗi | Nghĩa | Worker làm gì |
|---|---|---|
| `Retryable` | chắc chắn Meta chưa nhận (không nối được, 429, 503) | tự gửi lại, tối đa 6 lần |
| `Rejected` | Meta từ chối (các mã 4xx khác) | hỏng, không gửi lại |
| `Uncertain` | có thể đã nhận và tính tiền (đứt mạng, 5xx) | không gửi lại; dò trên Meta hoặc chờ người dùng |

**Khi không chắc thì dùng `Uncertain`.** Báo nhầm thành `Retryable` là trả tiền hai lần. Mọi lệnh có tính tiền phải đi qua `client.create()`, không dùng hàm khác.

Giá ước tính được ghi vào trần ngày trước khi gửi, sau đó thay bằng giá thật nếu tính được.

## Một tin của khách đi qua đâu

```
writing (Muse soạn) -> review (chờ duyệt) -> approved -> sending -> sent
        |          \-> approved (chế độ tự gửi)            |-> failed     (chắc chắn chưa gửi)
        |-> needs_person (Muse không tự trả lời được)       '-> uncertain  (có thể đã gửi, không gửi lại)
        '-> skipped (đã có người trả lời, khách nhắn tin mới hơn, quá 24 giờ)
```

## Thêm một API mới

1. Tạo `jobs/<tên>.py`:

```python
class MusicJob(JobType):
    name = "nhac"
    model = "tên-model"
    description = "tạo nhạc"

    def estimate(self, body: dict) -> float:
        require_text(body, "prompt")
        return 0.05

    def send(self, job: Job, context: Context) -> Done:
        body = self.embed(job.body, context)
        response = context.client.create("/duong-dan", json=body)
        return Done([context.save("nhac.mp3", response.content)])
```

2. Thêm `MusicJob()` vào `jobs/__init__.py`. Lệnh `them`, `bat`, `xem` tự nhận loại mới.
3. Thêm một mục vào `TYPES` trong `web/static/app.js` (có bài thử nhắc nếu quên) và một dòng service trong `docker-compose.yml`.
4. Thêm câu trả lời giả vào `tests/conftest.py`, một dòng vào `test_success` trong `tests/test_jobs.py` và file mẫu `vi_du/nhac.json`.

API phải chờ (như video) thì `send` trả `Running(mã, số giây)` và viết thêm `poll`. Dò lại được sau khi mất mạng thì đặt `can_reconcile = True` và viết `reconcile`.

## Bộ thử

Dùng máy chủ Meta giả trong `tests/conftest.py`, không tốn tiền: `test_jobs.py` (từng API), `test_money.py` (không trả tiền hai lần), `test_cli.py` (lệnh thật), `test_web.py` (giao diện), `test_facebook.py` (kênh, dùng Facebook giả trong `fake_facebook.py`). GitHub tự chạy sau mỗi lần đẩy code.

Đổi bảng trong `store.py` thì file `jobs.db` cũ không tự cập nhật: phải viết bước chuyển đổi hoặc bắt đầu bằng kho mới.
