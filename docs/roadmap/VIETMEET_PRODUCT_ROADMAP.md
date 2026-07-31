# VietMeet AI — Product Development Roadmap

## 1. Tổng quan hiện trạng

VietMeet AI hiện là một **technical MVP thiên về backend**, tập trung vào việc chuyển audio cuộc họp tiếng Việt thành transcript có timestamp và chạy cục bộ.

Luồng xử lý hiện tại:

```text
Upload WAV/MP3/M4A
        ↓
Kiểm tra file bằng ffprobe
        ↓
Tạo transcription job trong PostgreSQL
        ↓
Worker nhận job
        ↓
FFmpeg chuẩn hoá audio
        ↓
VAD + chunking
        ↓
faster-whisper transcription
        ↓
Merge timestamp
        ↓
Lưu transcript
        ↓
Frontend phát audio và seek theo transcript
```

Các thành phần đã tương đối chắc:

- FastAPI backend
- PostgreSQL, SQLAlchemy và Alembic
- Job queue bằng `FOR UPDATE SKIP LOCKED`
- Worker GPU có advisory lock
- FFmpeg audio normalization
- VAD, chunking và merge timestamp
- faster-whisper inference
- Docker Compose CPU/GPU
- React/Vite frontend cơ bản
- Bộ test backend lớn
- Benchmark VIVOS

Tuy nhiên, hệ thống hiện chưa phải một product hoàn chỉnh vì còn thiếu:

- Authentication và authorization
- Meeting history
- Quản lý vòng đời dữ liệu
- Thiết kế storage rõ ràng
- Transcript editing
- Export
- Speaker diarization
- Meeting summary và action items
- Retry, monitoring và production operations
- Frontend đủ hoàn chỉnh cho người dùng thực tế

---

# 2. Mục tiêu phát triển tổng thể

Roadmap được chia thành ba giai đoạn chính:

```text
Giai đoạn 1
Local Product MVP
        ↓
Giai đoạn 2
Multi-user Web Product
        ↓
Giai đoạn 3
Meeting Intelligence Platform
```

## Nguyên tắc triển khai

1. Không thêm AI feature mới khi dữ liệu và luồng người dùng cơ bản chưa ổn định.
2. Không public hệ thống trước khi có authentication, authorization và data lifecycle.
3. Ưu tiên hoàn thiện một luồng sử dụng xuyên suốt trước khi mở rộng nhiều tính năng.
4. Mỗi feature phải có test, migration, error handling và tiêu chí hoàn thành rõ ràng.
5. Tách rõ phần transcription engine, product backend và frontend experience.

---

# 3. Giai đoạn 1 — Local Product MVP

## 3.1. Mục tiêu

Biến VietMeet từ một backend-heavy prototype thành một sản phẩm local mà một người dùng có thể chạy và sử dụng trên máy cá nhân.

Sau giai đoạn này, người dùng phải có thể:

- Mở ứng dụng
- Upload nhiều cuộc họp
- Theo dõi tiến trình xử lý
- Xem lại lịch sử
- Phát audio đồng bộ với transcript
- Chỉnh sửa transcript
- Tìm kiếm nội dung
- Export transcript
- Xoá meeting và dữ liệu liên quan

Giai đoạn này chưa bắt buộc có multi-user hoặc public deployment.

---

## 3.2. Phạm vi chức năng

### A. Meeting Dashboard

Xây dựng dashboard hiển thị toàn bộ meeting đã upload.

Thông tin mỗi meeting:

- Tên meeting
- Tên file gốc
- Thời lượng audio
- Ngày tạo
- Trạng thái xử lý
- Tiến độ hiện tại
- Số lượng transcript segment
- Thời gian xử lý
- Trạng thái lỗi nếu có

Các trạng thái đề xuất:

```text
UPLOADED
QUEUED
VALIDATING
NORMALIZING
TRANSCRIBING
MERGING
COMPLETED
FAILED
CANCELLED
```

### B. Meeting Detail Page

Trang chi tiết meeting gồm:

- Audio player
- Danh sách transcript segment
- Timestamp bắt đầu và kết thúc
- Click segment để seek audio
- Highlight segment đang phát
- Auto-scroll theo audio
- Nút chỉnh sửa transcript
- Nút retry nếu job thất bại
- Nút export
- Nút xoá meeting

### C. Transcript Editing

Cho phép người dùng:

- Sửa nội dung từng segment
- Gộp hai segment
- Tách một segment
- Sửa timestamp
- Hoàn tác thay đổi gần nhất
- Lưu trạng thái chỉnh sửa

Mỗi transcript segment nên có:

```text
id
meeting_id
segment_index
start_time
end_time
text
original_text
is_edited
created_at
updated_at
```

### D. Search trong transcript

Hỗ trợ:

- Tìm kiếm từ khoá
- Highlight kết quả
- Click kết quả để seek audio
- Hiển thị số lượng kết quả

Giai đoạn đầu chỉ cần full-text search cơ bản, chưa cần semantic search.

### E. Export

Hỗ trợ tối thiểu:

- TXT
- SRT
- JSON

Nên thêm DOCX sau khi TXT/SRT ổn định.

Nội dung export cần dùng transcript đã chỉnh sửa, không phải transcript gốc.

### F. Delete Meeting

Khi xoá meeting phải xoá đồng bộ:

- Meeting record
- Job record
- Transcript segments
- Original audio
- Normalized audio
- Generated exports
- Temporary chunks

Xoá phải an toàn và có confirmation từ frontend.

---

## 3.3. Thiết kế dữ liệu giai đoạn 1

### Bảng `meetings`

```text
id UUID PRIMARY KEY
name VARCHAR
original_filename VARCHAR
stored_filename VARCHAR
audio_path VARCHAR
normalized_audio_path VARCHAR
mime_type VARCHAR
file_size BIGINT
duration_seconds FLOAT
status VARCHAR
progress INTEGER
current_stage VARCHAR
error_code VARCHAR NULL
error_message TEXT NULL
created_at TIMESTAMP
updated_at TIMESTAMP
completed_at TIMESTAMP NULL
```

### Bảng `transcription_jobs`

```text
id UUID PRIMARY KEY
meeting_id UUID FOREIGN KEY
status VARCHAR
attempt_count INTEGER
worker_id VARCHAR NULL
started_at TIMESTAMP NULL
finished_at TIMESTAMP NULL
last_error TEXT NULL
created_at TIMESTAMP
updated_at TIMESTAMP
```

### Bảng `transcript_segments`

```text
id UUID PRIMARY KEY
meeting_id UUID FOREIGN KEY
segment_index INTEGER
start_time FLOAT
end_time FLOAT
text TEXT
original_text TEXT
is_edited BOOLEAN
confidence FLOAT NULL
created_at TIMESTAMP
updated_at TIMESTAMP
```

### Bảng `meeting_exports`

```text
id UUID PRIMARY KEY
meeting_id UUID FOREIGN KEY
format VARCHAR
file_path VARCHAR
created_at TIMESTAMP
```

---

## 3.4. Storage giai đoạn 1

Dùng local filesystem nhưng phải có cấu trúc rõ ràng.

```text
storage/
├── meetings/
│   └── <meeting_id>/
│       ├── original/
│       │   └── source.m4a
│       ├── normalized/
│       │   └── audio.wav
│       ├── chunks/
│       ├── exports/
│       │   ├── transcript.txt
│       │   └── transcript.srt
│       └── metadata.json
└── temp/
```

Nguyên tắc:

- Không dùng filename từ client làm đường dẫn thật.
- Mỗi meeting có thư mục riêng theo UUID.
- File tạm phải được xoá sau khi hoàn tất hoặc thất bại.
- Đường dẫn lưu trong database phải được kiểm tra trước khi truy cập.

---

## 3.5. API giai đoạn 1

### Meeting

```http
POST   /api/meetings
GET    /api/meetings
GET    /api/meetings/{meeting_id}
DELETE /api/meetings/{meeting_id}
POST   /api/meetings/{meeting_id}/retry
```

### Audio

```http
GET /api/meetings/{meeting_id}/audio
```

Audio endpoint cần hỗ trợ HTTP Range để seek mượt.

### Transcript

```http
GET   /api/meetings/{meeting_id}/transcript
PATCH /api/meetings/{meeting_id}/transcript/segments/{segment_id}
POST  /api/meetings/{meeting_id}/transcript/segments/{segment_id}/split
POST  /api/meetings/{meeting_id}/transcript/segments/merge
```

### Search

```http
GET /api/meetings/{meeting_id}/search?q=<keyword>
```

### Export

```http
POST /api/meetings/{meeting_id}/exports
GET  /api/meetings/{meeting_id}/exports/{export_id}
```

---

## 3.6. Frontend giai đoạn 1

### Các màn hình cần có

```text
/
├── Dashboard
├── Upload modal/page
├── Meeting detail
├── Processing state
├── Error state
└── Settings local
```

### Dashboard

- Header và project branding
- Upload button nổi bật
- Meeting cards hoặc table
- Filter theo trạng thái
- Search theo tên meeting
- Empty state
- Skeleton loading
- Error state

### Upload Flow

- Drag and drop
- Hiển thị định dạng hỗ trợ
- Hiển thị dung lượng tối đa
- Kiểm tra lỗi trước khi upload
- Progress upload riêng
- Processing progress riêng
- Cho phép đặt tên meeting

### Meeting Detail

Bố cục đề xuất:

```text
┌──────────────────────────────────────────────────────┐
│ Meeting title                         Export  Delete │
├──────────────────────────────────────────────────────┤
│ Audio player                                        │
├──────────────────────────────────────────────────────┤
│ Search transcript                                   │
├───────────────────────┬──────────────────────────────┤
│ Timestamp             │ Transcript content           │
│ 00:00 - 00:08         │ ...                          │
│ 00:08 - 00:14         │ ...                          │
└───────────────────────┴──────────────────────────────┘
```

### UX bắt buộc

- Không reload trang để cập nhật tiến trình
- Polling hoặc Server-Sent Events
- Retry rõ ràng khi fail
- Không mất dữ liệu khi chỉnh sửa
- Có confirmation trước khi xoá
- Hiển thị lỗi dễ hiểu, không show stack trace

---

## 3.7. Backend và worker improvements

### Retry cơ bản

Ngay cả local MVP cũng nên hỗ trợ:

- Retry thủ công
- Reset trạng thái job an toàn
- Không ghi đè transcript hoàn chỉnh
- Cleanup partial artifacts

### Idempotency

Mỗi stage cần kiểm tra output đã tồn tại trước khi chạy lại.

Ví dụ:

```text
Nếu normalized WAV hợp lệ đã tồn tại
→ bỏ qua bước normalize

Nếu transcript hoàn chỉnh đã được commit
→ không chạy transcription lại
```

### Error classification

Tách lỗi thành nhóm:

```text
INVALID_AUDIO
UNSUPPORTED_FORMAT
FFMPEG_FAILED
MODEL_LOAD_FAILED
TRANSCRIPTION_FAILED
DATABASE_FAILED
STORAGE_FAILED
UNKNOWN_ERROR
```

---

## 3.8. Testing giai đoạn 1

### Backend tests

- Meeting CRUD
- Upload validation
- Job state transition
- Retry flow
- Transcript edit
- Segment split/merge
- Export TXT/SRT/JSON
- Delete cleanup
- Audio Range request
- Path traversal protection

### Worker tests

- Normalize stage
- Chunk generation
- Timestamp merge
- Retry after partial failure
- Idempotent stage execution
- Cleanup temp files

### Frontend tests

- Upload flow
- Processing progress
- Meeting list
- Audio seek by transcript click
- Transcript editing
- Export action
- Delete confirmation
- Failed job retry

### End-to-end tests

Tối thiểu một luồng:

```text
Upload audio
→ chờ processing
→ mở meeting
→ click transcript
→ edit transcript
→ export SRT
→ delete meeting
```

---

## 3.9. Tiêu chí hoàn thành giai đoạn 1

Giai đoạn 1 hoàn thành khi:

- [ ] Một người dùng có thể quản lý nhiều meeting local
- [ ] Có dashboard và meeting history
- [ ] Upload và processing hoạt động xuyên suốt
- [ ] Có transcript detail hoàn chỉnh
- [ ] Có edit transcript
- [ ] Có search keyword
- [ ] Có export TXT/SRT/JSON
- [ ] Có retry thủ công
- [ ] Có xoá toàn bộ dữ liệu meeting
- [ ] Có frontend test cơ bản
- [ ] Có end-to-end test
- [ ] Docker Compose chạy được toàn bộ hệ thống
- [ ] README mô tả đúng local product scope

---

# 4. Giai đoạn 2 — Multi-user Web Product

## 4.1. Mục tiêu

Biến VietMeet thành một ứng dụng web có thể phục vụ nhiều người dùng an toàn.

Sau giai đoạn này, hệ thống phải có:

- Tài khoản người dùng
- Phân quyền dữ liệu
- Object storage
- Quota
- Rate limiting
- Retention policy
- Background job retry
- CI/CD
- Monitoring cơ bản
- Public deployment an toàn

---

## 4.2. Authentication

Hỗ trợ:

- Đăng ký
- Đăng nhập
- Đăng xuất
- Refresh token hoặc secure session
- Quên mật khẩu
- Xác minh email nếu public

Có thể chọn một trong hai hướng:

### Hướng A — Tự quản lý auth

- FastAPI auth
- Password hash bằng Argon2 hoặc bcrypt
- Access token ngắn hạn
- Refresh token rotation
- Secure HttpOnly cookie

### Hướng B — Dùng auth provider

- Firebase Authentication
- Supabase Auth
- Auth0
- Clerk

Đối với portfolio, tự triển khai auth giúp thể hiện năng lực backend. Tuy nhiên, dùng provider giúp giảm rủi ro security khi muốn public nhanh.

---

## 4.3. Authorization

Mọi meeting phải thuộc về một user.

Schema bổ sung:

```text
users
├── id
├── email
├── display_name
├── role
├── storage_used
├── storage_quota
├── created_at
└── updated_at
```

Bảng `meetings` bổ sung:

```text
owner_id UUID FOREIGN KEY users.id
```

Mọi endpoint phải kiểm tra:

```text
current_user.id == meeting.owner_id
```

Không được dựa vào việc UUID khó đoán để bảo vệ dữ liệu.

---

## 4.4. Object Storage

Chuyển file audio khỏi local filesystem sang S3-compatible storage.

Có thể dùng:

- MinIO khi local/self-hosted
- AWS S3
- Cloudflare R2
- Backblaze B2
- Supabase Storage

Cấu trúc object key:

```text
users/<user_id>/meetings/<meeting_id>/original/source.m4a
users/<user_id>/meetings/<meeting_id>/normalized/audio.wav
users/<user_id>/meetings/<meeting_id>/exports/transcript.srt
```

Không public bucket.

Download phải dùng:

- Backend-authorized streaming
- Hoặc signed URL có thời hạn ngắn

---

## 4.5. Quota và rate limiting

### Quota theo người dùng

Giới hạn đề xuất:

- Tổng storage
- Dung lượng mỗi upload
- Số meeting mỗi ngày
- Tổng phút audio mỗi tháng
- Số job đang chạy đồng thời

Ví dụ:

```text
Free plan
- 1 GB storage
- 300 MB mỗi file
- 120 phút transcription mỗi tháng
- 1 processing job đồng thời
```

### Rate limit

Áp dụng cho:

- Login
- Upload
- Create meeting
- Retry job
- Search
- Export

Có thể dùng Redis để lưu rate-limit counter.

---

## 4.6. Data lifecycle

### Retention policy

Cho phép cấu hình:

- Giữ vĩnh viễn
- Xoá audio gốc sau N ngày
- Chỉ giữ transcript
- Xoá tự động meeting cũ

### Soft delete và hard delete

Quy trình đề xuất:

```text
User delete
→ meeting chuyển sang DELETED
→ không còn hiển thị
→ background cleanup xoá object
→ database hard delete hoặc anonymize
```

### Export và delete dữ liệu

Người dùng cần có khả năng:

- Export toàn bộ dữ liệu
- Xoá một meeting
- Xoá toàn bộ account
- Xem dung lượng đang sử dụng

---

## 4.7. Queue và worker production

### Retry tự động

Mỗi job có:

- `attempt_count`
- `max_attempts`
- `next_retry_at`
- `last_error`

Backoff đề xuất:

```text
Lần 1: 30 giây
Lần 2: 2 phút
Lần 3: 10 phút
```

### Dead-letter handling

Job vượt quá số lần retry:

```text
status = DEAD_LETTER
```

Admin hoặc user có thể retry thủ công sau khi nguyên nhân được xử lý.

### Multi-worker

Tách queue theo loại tài nguyên:

```text
cpu_queue
├── validation
├── metadata extraction
├── export
└── cleanup

gpu_queue
├── transcription
└── diarization
```

### Worker health

Cần endpoint hoặc heartbeat:

```text
worker_id
queue_name
status
last_heartbeat
current_job_id
model_loaded
GPU memory usage
```

---

## 4.8. Security

### Bắt buộc

- TLS
- Secure cookie
- CSRF protection nếu dùng cookie session
- CORS allowlist
- Input validation
- Authorization mọi resource
- Signed URL có expiration
- Rate limiting
- Audit log
- Secret management
- Không log transcript hoặc audio path nhạy cảm

### Audit log

Lưu các sự kiện:

```text
LOGIN_SUCCESS
LOGIN_FAILED
MEETING_CREATED
MEETING_VIEWED
MEETING_DELETED
TRANSCRIPT_EXPORTED
TRANSCRIPT_UPDATED
ACCOUNT_DELETED
```

---

## 4.9. CI/CD

GitHub Actions pipeline đề xuất:

### Pull Request

```text
Backend
- Ruff check
- Ruff format check
- Pytest
- Alembic migration check

Frontend
- npm ci
- ESLint
- TypeScript check
- Vitest
- Production build

Security
- Dependency scan
- Secret scan
- Docker image scan
```

### Main branch

```text
- Build backend image
- Build frontend image
- Push image registry
- Run migrations
- Deploy staging
- Run smoke tests
- Manual approval
- Deploy production
```

---

## 4.10. Observability

### Logging

Structured JSON log gồm:

```text
request_id
user_id
meeting_id
job_id
worker_id
stage
duration_ms
error_code
```

Không log:

- Transcript đầy đủ
- Audio content
- Token
- Password
- Secret key

### Metrics

Theo dõi:

- Upload success rate
- Job success rate
- Processing duration
- Queue wait time
- RTF
- GPU utilization
- Worker failure count
- Storage usage
- API latency
- Error rate

### Alerting

Cảnh báo khi:

- Worker mất heartbeat
- Queue backlog tăng cao
- Job failure rate vượt ngưỡng
- Storage gần đầy
- Database connection lỗi
- GPU out-of-memory lặp lại

---

## 4.11. Frontend giai đoạn 2

Bổ sung:

- Login/register
- User profile
- Storage usage
- Quota progress
- Meeting ownership
- Account settings
- Retention settings
- Delete account
- Pagination
- Better filtering
- Toast notifications
- Responsive layout

---

## 4.12. Tiêu chí hoàn thành giai đoạn 2

- [ ] Có authentication hoàn chỉnh
- [ ] Mọi meeting có owner
- [ ] Authorization test đầy đủ
- [ ] Object storage private
- [ ] Có quota theo user
- [ ] Có rate limiting
- [ ] Có retention policy
- [ ] Có account export/delete
- [ ] Có retry tự động
- [ ] Có dead-letter handling
- [ ] Có worker heartbeat
- [ ] Có CI pipeline
- [ ] Có staging environment
- [ ] Có metrics và structured logging
- [ ] Có security review trước khi public

---

# 5. Giai đoạn 3 — Meeting Intelligence Platform

## 5.1. Mục tiêu

Mở rộng VietMeet từ transcription product thành một nền tảng meeting intelligence.

Sau giai đoạn này, hệ thống không chỉ chuyển giọng nói thành văn bản mà còn giúp người dùng hiểu, tìm kiếm và hành động dựa trên nội dung cuộc họp.

---

## 5.2. Speaker Diarization

### Mục tiêu

Xác định ai nói ở từng transcript segment.

Kết quả mong muốn:

```text
[00:00 - 00:08] Speaker 1: Chúng ta bắt đầu cuộc họp nhé.
[00:08 - 00:14] Speaker 2: Em sẽ báo cáo phần tiến độ.
```

### Phạm vi

- Diarization model
- Speaker label
- Merge diarization với whisper timestamps
- Cho phép đổi tên speaker
- Áp dụng tên speaker cho toàn bộ meeting
- Sửa speaker từng segment

### Schema bổ sung

```text
meeting_speakers
├── id
├── meeting_id
├── speaker_label
├── display_name
└── created_at
```

Transcript segment bổ sung:

```text
speaker_id UUID NULL
```

### Thách thức

- Speaker overlap
- Audio chất lượng thấp
- Nhiều người có giọng gần giống
- Timestamp giữa ASR và diarization không khớp hoàn toàn

Cần đánh giá riêng diarization error rate, không chỉ nhìn WER.

---

## 5.3. Meeting Summary

Tạo summary có cấu trúc:

```text
- Tổng quan
- Các chủ đề chính
- Quyết định đã đưa ra
- Vấn đề chưa giải quyết
- Action items
- Người phụ trách
- Deadline
```

### Nguyên tắc

- Summary phải dựa trên transcript
- Hiển thị citation tới timestamp
- Cho phép user kiểm tra lại nguồn
- Không tự khẳng định nội dung không có trong transcript
- Có nút regenerate
- Có chỉnh sửa thủ công

---

## 5.4. Action Items

Mỗi action item gồm:

```text
id
meeting_id
description
assignee
 due_date
status
source_segment_ids
confidence
created_at
updated_at
```

UI cho phép:

- Check completed
- Sửa người phụ trách
- Sửa deadline
- Nhảy tới đoạn audio nguồn
- Export action items

---

## 5.5. Semantic Search

Cho phép tìm theo ý nghĩa thay vì chỉ từ khoá.

Ví dụ:

```text
"Những rủi ro liên quan đến deadline là gì?"
```

Hệ thống trả về:

- Các transcript segment liên quan
- Timestamp
- Speaker
- Meeting title
- Mức độ liên quan

### Kiến trúc

```text
Transcript segment
→ chunking
→ embedding
→ vector storage
→ retrieval
→ reranking
→ kết quả có citation
```

Có thể dùng PostgreSQL + pgvector để tránh thêm hệ thống mới ở giai đoạn đầu.

---

## 5.6. Meeting Q&A

Cho phép hỏi đáp trên một meeting hoặc nhiều meeting.

Ví dụ:

- Ai chịu trách nhiệm làm phần backend?
- Deadline được thống nhất là ngày nào?
- Những vấn đề nào vẫn chưa có quyết định?
- Có ai phản đối phương án A không?

### Yêu cầu an toàn

- Chỉ dùng dữ liệu user được phép truy cập
- Citation bắt buộc
- Không trả lời khi không đủ bằng chứng
- Transcript được xem là dữ liệu không đáng tin trong prompt
- Chống prompt injection từ nội dung transcript

---

## 5.7. Meeting Collections và Workspace

Cho phép nhóm meeting theo:

- Project
- Team
- Client
- Topic
- Time period

Schema:

```text
workspaces
projects
project_meetings
workspace_members
workspace_roles
```

Role đề xuất:

```text
OWNER
ADMIN
EDITOR
VIEWER
```

---

## 5.8. Sharing và collaboration

- Share meeting có quyền
- Invite member
- Comment trên transcript
- Mention user
- Theo dõi lịch sử chỉnh sửa
- Version history
- Revoke access

Không dùng public UUID link làm cơ chế chia sẻ mặc định.

---

## 5.9. Advanced Export

Hỗ trợ:

- DOCX
- PDF
- Markdown
- SRT
- VTT
- JSON
- Summary report
- Action item report

Export cần cho phép chọn:

- Có hoặc không timestamp
- Có hoặc không speaker
- Transcript đầy đủ
- Chỉ summary
- Chỉ action items

---

## 5.10. Evaluation

### STT evaluation

- WER
- Normalized WER
- RTF
- Timestamp alignment error
- Long-audio failure rate
- Domain-specific WER

### Diarization evaluation

- DER
- Speaker confusion
- Overlap handling

### Summary evaluation

- Faithfulness
- Citation accuracy
- Missing key decisions
- Hallucination rate
- Human usefulness score

### Search và Q&A evaluation

- Recall@K
- Precision@K
- MRR
- Citation correctness
- Answer faithfulness

---

## 5.11. Tiêu chí hoàn thành giai đoạn 3

- [ ] Có speaker diarization
- [ ] Người dùng có thể rename speaker
- [ ] Có summary với citation
- [ ] Có action-item extraction
- [ ] Có semantic search
- [ ] Có meeting Q&A
- [ ] Có workspace/project
- [ ] Có sharing theo quyền
- [ ] Có advanced export
- [ ] Có evaluation dataset
- [ ] Có dashboard theo dõi chất lượng AI
- [ ] Có cơ chế từ chối trả lời khi thiếu bằng chứng

---

# 6. Thứ tự ưu tiên triển khai thực tế

## Sprint 1 — Meeting history và storage structure

- Chuẩn hoá schema meeting
- Tạo dashboard API
- Tạo meeting list frontend
- Chuẩn hoá local storage theo meeting UUID
- Thêm delete meeting

## Sprint 2 — Meeting detail hoàn chỉnh

- Audio Range support
- Transcript detail UI
- Current segment highlight
- Auto-scroll
- Better loading/error states

## Sprint 3 — Transcript tools

- Transcript editing
- Segment merge/split
- Keyword search
- Save edit state

## Sprint 4 — Export và retry

- TXT/SRT/JSON export
- Manual retry
- Idempotent workflow
- Cleanup partial artifacts
- End-to-end test

## Sprint 5 — Authentication

- User schema
- Login/register
- Session/token flow
- Meeting ownership
- Authorization tests

## Sprint 6 — Object storage và quota

- S3-compatible storage
- Signed URL hoặc authorized streaming
- Storage accounting
- Upload quota
- Rate limiting

## Sprint 7 — Production queue

- Retry backoff
- Dead-letter job
- Worker heartbeat
- Queue separation
- Metrics

## Sprint 8 — CI/CD và public deployment

- GitHub Actions
- Docker image build
- Staging deployment
- Security scan
- Smoke test
- Production checklist

## Sprint 9 — Speaker diarization

- Diarization pipeline
- Speaker assignment
- Rename speaker UI
- Evaluation

## Sprint 10 — Meeting intelligence

- Summary
- Action items
- Semantic search
- Meeting Q&A
- Citation validation

---

# 7. Kiến trúc mục tiêu

```text
┌──────────────────────────────────────────────────────────────┐
│                         React Frontend                       │
│ Dashboard · Meeting Detail · Transcript Editor · Search     │
└──────────────────────────────┬───────────────────────────────┘
                               │ HTTPS
┌──────────────────────────────▼───────────────────────────────┐
│                         FastAPI API                          │
│ Auth · Meetings · Transcript · Search · Export · Admin      │
└───────────────┬─────────────────────┬────────────────────────┘
                │                     │
        ┌───────▼────────┐    ┌───────▼────────┐
        │  PostgreSQL    │    │ Redis          │
        │ Metadata       │    │ Rate limit     │
        │ Jobs           │    │ Cache          │
        │ Transcript     │    │ Queue support  │
        │ pgvector       │    └────────────────┘
        └───────┬────────┘
                │
┌───────────────▼──────────────────────────────────────────────┐
│                     Worker Orchestration                    │
│ Validation · Normalize · STT · Diarization · Summary       │
└───────────────┬───────────────────────┬──────────────────────┘
                │                       │
       ┌────────▼────────┐     ┌────────▼────────┐
       │ CPU Workers     │     │ GPU Workers     │
       │ FFmpeg          │     │ faster-whisper │
       │ Export          │     │ Diarization    │
       │ Cleanup         │     │ Embeddings     │
       └────────┬────────┘     └────────┬────────┘
                │                       │
                └──────────┬────────────┘
                           │
                  ┌────────▼────────┐
                  │ Object Storage │
                  │ Audio          │
                  │ Export files   │
                  │ Temp artifacts │
                  └─────────────────┘
```

---

# 8. Những việc chưa nên ưu tiên ngay

Trước khi hoàn thành giai đoạn 1 và phần cốt lõi của giai đoạn 2, chưa nên dành nhiều thời gian cho:

- Mobile app
- Billing phức tạp
- Real-time meeting bot
- Calendar integration
- Zoom/Google Meet integration
- Nhiều LLM provider
- Custom model training quy mô lớn
- Microservice hoá toàn bộ hệ thống
- Kubernetes
- Multi-region deployment

Những phần này dễ làm dự án phình to nhưng chưa cải thiện trải nghiệm cốt lõi.

---

# 9. Product definition đề xuất

## Hiện tại

> VietMeet AI is a local-first Vietnamese meeting transcription engine with a web-based technical MVP.

## Sau giai đoạn 1

> VietMeet AI is a local Vietnamese meeting transcription application with timestamped transcripts, editing, search, export, and meeting history.

## Sau giai đoạn 2

> VietMeet AI is a secure multi-user web platform for Vietnamese meeting transcription and transcript management.

## Sau giai đoạn 3

> VietMeet AI is a Vietnamese meeting intelligence platform that transforms meeting audio into searchable transcripts, summaries, decisions, and actionable tasks.

---

# 10. Kết luận

VietMeet hiện đã có phần khó nhất của một AI transcription system: audio pipeline, worker, timestamp processing, VAD/chunking, model inference và backend test.

Phần cần phát triển tiếp không phải là thêm thật nhiều AI feature, mà là xây dựng lớp sản phẩm xung quanh bộ não hiện có:

```text
Data ownership
→ Meeting management
→ Transcript experience
→ Storage lifecycle
→ Security
→ Operations
→ Meeting intelligence
```

Thứ tự phát triển hợp lý nhất:

```text
Hoàn thiện local product
→ Bổ sung multi-user và security
→ Production operations
→ Speaker diarization
→ Summary, action items và Q&A
```

Đi theo thứ tự này giúp VietMeet giữ được điểm mạnh kỹ thuật hiện tại, đồng thời phát triển thành một sản phẩm có thể sử dụng thật thay vì chỉ là một demo STT có giao diện.
