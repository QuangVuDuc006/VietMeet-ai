import type {
  JobError,
  JobStatus,
  JobStatusResponse,
  MeetingUploadResponse,
  TranscriptResponse,
  TranscriptSegment,
} from "../types/api";

const configuredBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim() ?? "";
const apiBaseUrl = configuredBaseUrl.replace(/\/+$/, "");

type JsonRecord = Record<string, unknown>;

export class ApiError extends Error {
  readonly status: number | null;
  readonly code: string | null;

  constructor(message: string, options?: { status?: number; code?: string }) {
    super(message);
    this.name = "ApiError";
    this.status = options?.status ?? null;
    this.code = options?.code ?? null;
  }
}

function apiUrl(path: string): string {
  return `${apiBaseUrl}${path}`;
}

function isRecord(value: unknown): value is JsonRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function requireRecord(value: unknown, label: string): JsonRecord {
  if (!isRecord(value)) {
    throw new ApiError(`${label} không đúng định dạng.`);
  }
  return value;
}

function requireString(record: JsonRecord, key: string, label: string): string {
  const value = record[key];
  if (typeof value !== "string" || value.trim() === "") {
    throw new ApiError(`${label} thiếu trường ${key} hợp lệ.`);
  }
  return value;
}

function requireFiniteNumber(
  record: JsonRecord,
  key: string,
  label: string,
): number {
  const value = record[key];
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new ApiError(`${label} thiếu trường ${key} hợp lệ.`);
  }
  return value;
}

function parseJobError(value: unknown): JobError | null {
  if (value === null) {
    return null;
  }
  const record = requireRecord(value, "Lỗi xử lý");
  return {
    code: requireString(record, "code", "Lỗi xử lý"),
    message: requireString(record, "message", "Lỗi xử lý"),
  };
}

export function parseMeetingUploadResponse(
  value: unknown,
): MeetingUploadResponse {
  const record = requireRecord(value, "Phản hồi tạo cuộc họp");
  const status = requireString(record, "status", "Phản hồi tạo cuộc họp");
  const stage = requireString(record, "stage", "Phản hồi tạo cuộc họp");
  const progress = requireFiniteNumber(
    record,
    "progress",
    "Phản hồi tạo cuộc họp",
  );

  if (status !== "pending" || stage !== "queued" || progress !== 0) {
    throw new ApiError(
      "Máy chủ trả về trạng thái khởi tạo công việc không hợp lệ.",
    );
  }

  return {
    meeting_id: requireString(
      record,
      "meeting_id",
      "Phản hồi tạo cuộc họp",
    ),
    job_id: requireString(record, "job_id", "Phản hồi tạo cuộc họp"),
    status,
    stage,
    progress,
  };
}

export function parseJobStatusResponse(value: unknown): JobStatusResponse {
  const record = requireRecord(value, "Phản hồi trạng thái");
  const rawStatus = requireString(record, "status", "Phản hồi trạng thái");
  const allowedStatuses: readonly JobStatus[] = [
    "pending",
    "running",
    "completed",
    "failed",
  ];
  if (!allowedStatuses.includes(rawStatus as JobStatus)) {
    throw new ApiError("Máy chủ trả về trạng thái công việc không hợp lệ.");
  }

  const progress = requireFiniteNumber(
    record,
    "progress",
    "Phản hồi trạng thái",
  );
  if (progress < 0 || progress > 100) {
    throw new ApiError("Tiến độ công việc nằm ngoài khoảng từ 0 đến 100.");
  }

  const error = parseJobError(record.error);
  if (rawStatus === "completed" && progress !== 100) {
    throw new ApiError("Công việc hoàn tất nhưng tiến độ chưa đạt 100.");
  }
  if (rawStatus === "completed" && error !== null) {
    throw new ApiError("Công việc hoàn tất nhưng vẫn chứa thông tin lỗi.");
  }
  if (rawStatus === "failed" && error === null) {
    throw new ApiError("Công việc thất bại nhưng thiếu thông tin lỗi.");
  }

  return {
    job_id: requireString(record, "job_id", "Phản hồi trạng thái"),
    meeting_id: requireString(record, "meeting_id", "Phản hồi trạng thái"),
    status: rawStatus as JobStatus,
    stage: requireString(record, "stage", "Phản hồi trạng thái"),
    progress,
    error,
  };
}

function parseTranscriptSegment(
  value: unknown,
  index: number,
): TranscriptSegment {
  const label = `Phân đoạn bản ghi ${index + 1}`;
  const record = requireRecord(value, label);
  const sequenceNumber = requireFiniteNumber(record, "sequence_number", label);
  const startTime = requireFiniteNumber(record, "start_time", label);
  const endTime = requireFiniteNumber(record, "end_time", label);
  const text = requireString(record, "text", label);

  if (
    !Number.isInteger(sequenceNumber) ||
    sequenceNumber < 0 ||
    startTime < 0 ||
    endTime < startTime
  ) {
    throw new ApiError(`${label} có mốc thời gian hoặc thứ tự không hợp lệ.`);
  }

  return {
    sequence_number: sequenceNumber,
    start_time: startTime,
    end_time: endTime,
    text,
  };
}

export function parseTranscriptResponse(value: unknown): TranscriptResponse {
  const record = requireRecord(value, "Phản hồi bản ghi");
  if (!Array.isArray(record.segments)) {
    throw new ApiError("Phản hồi bản ghi thiếu danh sách phân đoạn.");
  }

  return {
    meeting_id: requireString(record, "meeting_id", "Phản hồi bản ghi"),
    language: requireString(record, "language", "Phản hồi bản ghi"),
    model: requireString(record, "model", "Phản hồi bản ghi"),
    segments: record.segments.map(parseTranscriptSegment),
  };
}

function decodeXhrResponse(xhr: XMLHttpRequest): unknown {
  try {
    if (xhr.response !== null && xhr.response !== "") {
      return xhr.response;
    }
  } catch {
    return null;
  }
  let responseText: string;
  try {
    responseText = xhr.responseText;
  } catch {
    return null;
  }
  if (responseText === "") {
    return null;
  }
  try {
    return JSON.parse(responseText) as unknown;
  } catch {
    return null;
  }
}

function errorFromPayload(
  payload: unknown,
  fallback: string,
  status: number,
): ApiError {
  if (isRecord(payload)) {
    const backendError = payload.error;
    if (
      isRecord(backendError) &&
      typeof backendError.message === "string" &&
      backendError.message.trim() !== ""
    ) {
      return new ApiError(backendError.message, {
        status,
        code:
          typeof backendError.code === "string"
            ? backendError.code
            : undefined,
      });
    }
    const detail = payload.detail;
    if (typeof detail === "string" && detail.trim() !== "") {
      return new ApiError(detail, { status });
    }
    if (isRecord(detail) && typeof detail.message === "string") {
      return new ApiError(detail.message, {
        status,
        code: typeof detail.code === "string" ? detail.code : undefined,
      });
    }
  }
  return new ApiError(fallback, { status });
}

export interface UploadMeetingOptions {
  file: File;
  title?: string;
  signal: AbortSignal;
  onProgress: (progress: number) => void;
}

export function uploadMeeting({
  file,
  title,
  signal,
  onProgress,
}: UploadMeetingOptions): Promise<MeetingUploadResponse> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException("Yêu cầu đã bị hủy.", "AbortError"));
      return;
    }

    const xhr = new XMLHttpRequest();
    const abortRequest = () => xhr.abort();
    const cleanup = () => signal.removeEventListener("abort", abortRequest);

    xhr.open("POST", apiUrl("/api/v1/meetings"));
    xhr.responseType = "json";
    xhr.setRequestHeader("Accept", "application/json");

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)));
      }
    };

    xhr.onload = () => {
      cleanup();
      const payload = decodeXhrResponse(xhr);
      if (xhr.status !== 202) {
        reject(
          errorFromPayload(
            payload,
            "Không thể tạo công việc chuyển lời nói.",
            xhr.status,
          ),
        );
        return;
      }
      try {
        resolve(parseMeetingUploadResponse(payload));
      } catch (error) {
        reject(error);
      }
    };
    xhr.onerror = () => {
      cleanup();
      reject(new ApiError("Không thể kết nối đến máy chủ VietMeet."));
    };
    xhr.onabort = () => {
      cleanup();
      reject(new DOMException("Yêu cầu đã bị hủy.", "AbortError"));
    };

    signal.addEventListener("abort", abortRequest, { once: true });

    const formData = new FormData();
    formData.append("file", file);
    const normalizedTitle = title?.trim();
    if (normalizedTitle) {
      formData.append("title", normalizedTitle);
    }
    xhr.send(formData);
  });
}

async function requestJson(path: string, signal: AbortSignal): Promise<unknown> {
  const requestController = new AbortController();
  const abortRequest = () => requestController.abort(signal.reason);
  const timeout = window.setTimeout(() => requestController.abort(), 10_000);
  signal.addEventListener("abort", abortRequest, { once: true });
  let response: Response;
  try {
    response = await fetch(apiUrl(path), {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: requestController.signal,
    });
  } catch (error) {
    if (requestController.signal.aborted && !signal.aborted) {
      throw new ApiError("Máy chủ phản hồi quá thời gian cho phép.");
    }
    throw error;
  } finally {
    window.clearTimeout(timeout);
    signal.removeEventListener("abort", abortRequest);
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    throw errorFromPayload(
      payload,
      "Máy chủ không thể hoàn tất yêu cầu.",
      response.status,
    );
  }
  return payload;
}

export async function getJobStatus(
  jobId: string,
  signal: AbortSignal,
): Promise<JobStatusResponse> {
  return parseJobStatusResponse(
    await requestJson(
      `/api/v1/jobs/${encodeURIComponent(jobId)}`,
      signal,
    ),
  );
}

export async function getTranscript(
  meetingId: string,
  signal: AbortSignal,
): Promise<TranscriptResponse> {
  return parseTranscriptResponse(
    await requestJson(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/transcript`,
      signal,
    ),
  );
}
