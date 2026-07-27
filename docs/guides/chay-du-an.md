# Hướng dẫn chạy VietMeet AI

## Yêu cầu

- Docker Desktop đang chạy với Linux containers.
- Máy dùng GPU cần NVIDIA driver, WSL 2 và Docker Desktop GPU support.
- Chạy lệnh trong thư mục gốc của dự án, nơi có `docker-compose.yml`.

## Chạy bằng GPU (khuyến nghị)

```powershell
$env:COMPOSE_PARALLEL_LIMIT = "1"
docker compose -f docker-compose.yml -f docker-compose.gpu.yml build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --no-build
```

Lần chạy đầu tiên có thể mất nhiều thời gian để tải CUDA image và model Whisper. Những lần sau
sẽ nhanh hơn nhờ Docker build cache và volume `whisper_model_cache`. Giới hạn build tuần tự giúp
tránh Docker hết RAM khi đồng thời build image CUDA và các service khác.

Kiểm tra GPU bên trong worker:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml exec worker python -c "import ctranslate2; print(ctranslate2.get_cuda_device_count())"
```

Kết quả mong đợi là `1` hoặc lớn hơn.

## Chạy bằng CPU

Trong `.env`, đặt:

```env
WHISPER_DEVICE=cpu
WHISPER_COMPUTE_TYPE=int8
WHISPER_MODEL_SIZE=small
```

Đảm bảo mỗi biến trên chỉ xuất hiện một lần trong `.env`; nếu khai báo trùng, giá trị cuối cùng sẽ
được sử dụng.

Sau đó chạy:

```powershell
docker compose up -d --build
```

CPU không yêu cầu NVIDIA runtime nhưng xử lý âm thanh sẽ chậm hơn GPU.

## Địa chỉ sử dụng

| Thành phần | Địa chỉ |
| --- | --- |
| Giao diện VietMeet | <http://localhost:3000> |
| API | <http://localhost:8000> |
| Swagger API Docs | <http://localhost:8000/docs> |
| API health check | <http://localhost:8000/health> |
| PostgreSQL | `127.0.0.1:5432` |

Sau khi chạy Compose, mở <http://localhost:3000>, chọn file WAV, MP3 hoặc M4A rồi tạo bản ghi.

## Kiểm tra trạng thái

GPU mode:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml ps
docker compose -f docker-compose.yml -f docker-compose.gpu.yml logs -f worker
```

CPU mode:

```powershell
docker compose ps
docker compose logs -f worker
```

Các service `db`, `api`, `worker` và `web` cần ở trạng thái `Up`; service `migrate` hoàn tất bình
thường với trạng thái `Exited (0)`.

## Khởi động lại sau khi sửa code

GPU mode:

```powershell
$env:COMPOSE_PARALLEL_LIMIT = "1"
docker compose -f docker-compose.yml -f docker-compose.gpu.yml build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --no-build --force-recreate
```

CPU mode:

```powershell
docker compose up -d --build --force-recreate
```

## Dừng dự án

GPU mode:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml down
```

CPU mode:

```powershell
docker compose down
```

Các lệnh trên không xóa dữ liệu PostgreSQL hoặc model cache. Chỉ dùng tùy chọn `-v` khi thực sự
muốn xóa các volume và dữ liệu đã lưu.

## Lỗi thường gặp

- `CUDA devices: 0`: worker chưa được chạy với `docker-compose.gpu.yml`, hoặc Docker Desktop chưa
  được cấp quyền truy cập GPU.
- `model is unavailable`: kiểm tra `docker compose ... logs worker`; thường do cấu hình CUDA hoặc
  quá trình tải model chưa hoàn thành.
- Không mở được web: chạy `docker compose ... ps` và xác nhận `api` cùng `web` đang healthy.
- Sau khi thay đổi source mà hành vi chưa đổi: rebuild image với `--build --force-recreate`.
