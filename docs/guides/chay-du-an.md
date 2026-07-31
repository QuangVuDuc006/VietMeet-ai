# Chạy VietMeet AI bằng Docker

Tài liệu này hướng dẫn chạy VietMeet AI trên máy local bằng Docker Desktop.
Chọn **một** chế độ: GPU (khuyến nghị nếu máy có NVIDIA GPU) hoặc CPU.

## 1. Điều kiện trước khi chạy

1. Mở **Docker Desktop** và đợi trạng thái `Engine running`.
2. Docker Desktop phải dùng **Linux containers**.
3. Mở PowerShell tại thư mục gốc dự án — nơi có `docker-compose.yml`.
4. Tạo file `.env` nếu chưa có:

   ```powershell
   Copy-Item .env.example .env
   ```

5. Kiểm tra Docker đã sẵn sàng:

   ```powershell
   docker version
   ```

Lệnh trên phải hiển thị cả phần `Client` và `Server`. Nếu báo lỗi liên quan đến
`dockerDesktopLinuxEngine`, hãy mở hoặc khởi động lại Docker Desktop trước khi tiếp tục.

## 2. Chạy bằng GPU NVIDIA (khuyến nghị)

Chế độ này yêu cầu NVIDIA driver, WSL 2 và Docker Desktop đã bật GPU support.
File `docker-compose.gpu.yml` tự đặt worker thành `cuda`, `float16` và model `small`;
không cần sửa các biến Whisper trong `.env` để chạy GPU.

### Lần chạy đầu tiên hoặc sau khi clone dự án

```powershell
$env:COMPOSE_PARALLEL_LIMIT = "1"
docker compose -f docker-compose.yml -f docker-compose.gpu.yml build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --no-build
```

Lần đầu có thể mất thời gian để tải CUDA image và model Whisper. Các lần sau nhanh hơn
nhờ Docker build cache và volume lưu model.

### Sau khi sửa code

```powershell
$env:COMPOSE_PARALLEL_LIMIT = "1"
docker compose -f docker-compose.yml -f docker-compose.gpu.yml build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --no-build --force-recreate
```

`--force-recreate` thay container cũ bằng container dùng image mới. Không cần chạy
`down` trước; database, API và web vẫn có thể tiếp tục chạy trong lúc worker được thay.

### Khi thay đổi Dockerfile GPU hoặc gặp lỗi thiếu thư viện CUDA

Nếu worker báo `Library libcublas.so.12 is not found or cannot be loaded`, build lại sạch
cache riêng worker rồi thay worker:

```powershell
$env:COMPOSE_PARALLEL_LIMIT = "1"
docker compose -f docker-compose.yml -f docker-compose.gpu.yml build --no-cache worker
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --no-build --force-recreate worker
```

Kiểm tra Docker đã cấp GPU cho worker:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml exec worker python -c "import ctranslate2; print(ctranslate2.get_cuda_device_count())"
```

Kết quả mong đợi là `1` hoặc lớn hơn.

## 3. Chạy bằng CPU

Trong `.env`, bảo đảm chỉ có một khai báo cho mỗi biến sau:

```env
WHISPER_DEVICE=cpu
WHISPER_COMPUTE_TYPE=int8
WHISPER_MODEL_SIZE=small
```

Sau đó build và chạy:

```powershell
docker compose up -d --build
```

CPU không cần NVIDIA runtime nhưng xử lý âm thanh chậm hơn GPU.

## 4. Mở ứng dụng

Sau khi các container đã chạy, truy cập:

| Thành phần | Địa chỉ |
| --- | --- |
| Giao diện VietMeet | <http://localhost:3000> |
| API | <http://localhost:8000> |
| Swagger API Docs | <http://localhost:8000/docs> |
| API health check | <http://localhost:8000/health> |
| PostgreSQL | `127.0.0.1:5432` |

Nếu vừa cập nhật giao diện mà trình duyệt chưa đổi, hard refresh bằng `Ctrl + F5`.

## 5. Kiểm tra trạng thái và log

GPU mode:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml ps --all
docker compose -f docker-compose.yml -f docker-compose.gpu.yml logs -f worker
```

CPU mode:

```powershell
docker compose ps --all
docker compose logs -f worker
```

Các service `db`, `api`, `worker` và `web` cần có trạng thái `Up`; `api` và `web` nên
healthy. Service `migrate` chạy migration một lần rồi có trạng thái `Exited (0)`, đây là
bình thường.

Thoát chế độ xem log bằng `Ctrl + C`; các container vẫn chạy nền.

## 6. Khi xử lý audio thất bại

Thông báo `Speech-to-text processing failed` nghĩa là web/API đã nhận file, nhưng worker
gặp lỗi ở bước chuyển giọng nói thành văn bản. Xem nguyên nhân bằng log worker:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml logs --tail 150 worker
```

Lệnh trên dành cho GPU; nếu đang ở CPU mode, bỏ hai phần `-f ...` của file GPU.
Một số tình huống thường gặp:

- `CUDA devices: 0`: Docker Desktop chưa cấp GPU hoặc đang chạy sai chế độ Compose. Chạy
  lại theo phần GPU và kiểm tra lệnh `ctranslate2` ở trên.
- `libcublas.so.12 is not found`: làm theo phần build sạch worker GPU ở mục 2.
- `model is unavailable`: kiểm tra mạng, sau đó theo dõi `logs -f worker` để model tải xong.
- API/web không mở được: kiểm tra `ps --all` và log `api` hoặc `web`.

## 7. Dừng và chạy lại dự án

Dừng container nhưng giữ database, uploads và model cache:

GPU mode:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml down
```

CPU mode:

```powershell
docker compose down
```

Để chạy lại, dùng lại lệnh trong mục 2 hoặc mục 3. Không dùng `-v` trừ khi thực sự muốn
xóa toàn bộ Docker volumes, bao gồm database và model cache.
