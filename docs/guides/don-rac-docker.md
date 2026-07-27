# Dọn rác Docker

## Kiểm tra dung lượng

```powershell
docker system df
docker ps -a
```

## Xóa container benchmark cũ

```powershell
$oldBench = docker ps -a --filter status=exited --format "{{.Names}}" |
    Where-Object { $_ -match '^vietmeet-(bench-|long-audio-)' }

$oldBench
docker rm $oldBench
```

Nhớ xem danh sách `$oldBench` trước khi xóa.

## Dọn cache build

Chỉ chạy khi cột `RECLAIMABLE` có dung lượng lớn:

```powershell
docker builder prune
```

## Lấy lại dung lượng ổ C

Thoát Docker Desktop. Mở PowerShell bằng **Run as administrator** rồi chạy:

```powershell
wsl --shutdown
Optimize-VHD -Path "$env:LOCALAPPDATA\Docker\wsl\disk\docker_data.vhdx" -Mode Full
Get-PSDrive C
```

## Chạy dự án

Chạy bình thường:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d
```

Chỉ thêm `--build` khi vừa sửa code hoặc Dockerfile. Không cần dùng `--force-recreate`.

> Không chạy `docker system prune --volumes` vì có thể mất database và model Whisper.
