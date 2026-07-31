import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, retryMeeting } from "../api/client";

type RetryMeetingStatus = "idle" | "retrying" | "error" | "success";

export type RetryMeetingOutcome =
  | {
      kind: "accepted";
      meetingId: string;
      jobId: string;
    }
  | {
      kind: "missing";
      meetingId: string;
    };

function readableRetryError(error: unknown): string {
  if (
    error instanceof ApiError &&
    (error.code === "meeting_original_audio_unavailable" ||
      error.code === "meeting_storage_reference_invalid")
  ) {
    return "Không tìm thấy audio gốc hợp lệ để xử lý lại. Dữ liệu cuộc họp vẫn được giữ nguyên.";
  }
  if (
    error instanceof ApiError &&
    error.code === "meeting_retry_edited_transcript"
  ) {
    return "Cuộc họp có nội dung bản ghi đã chỉnh sửa nên chưa thể thử lại tự động.";
  }
  if (
    error instanceof ApiError &&
    (error.status === 409 ||
      error.code === "meeting_retry_in_progress" ||
      error.code === "meeting_retry_not_allowed")
  ) {
    return "Trạng thái cuộc họp đã thay đổi. Hãy cập nhật danh sách rồi thử lại nếu cuộc họp vẫn thất bại.";
  }
  if (
    error instanceof ApiError &&
    (error.code === "meeting_retry_cleanup_failed" ||
      error.code === "meeting_retry_failed")
  ) {
    return "Chưa thể đưa cuộc họp vào hàng đợi. Dữ liệu hiện tại vẫn được giữ nguyên; vui lòng thử lại.";
  }
  if (error instanceof ApiError && error.message.trim()) {
    return error.message;
  }
  return "Không thể kết nối để thử lại xử lý. Vui lòng kiểm tra máy chủ và thử lại.";
}

export function useRetryMeeting(meetingId: string) {
  const [status, setStatus] = useState<RetryMeetingStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      controllerRef.current?.abort();
      controllerRef.current = null;
    },
    [meetingId],
  );

  const submit = useCallback(async (): Promise<RetryMeetingOutcome | null> => {
    if (controllerRef.current !== null) {
      return null;
    }

    const controller = new AbortController();
    controllerRef.current = controller;
    setStatus("retrying");
    setError(null);

    try {
      const queued = await retryMeeting(meetingId, controller.signal);
      if (controllerRef.current !== controller) {
        return null;
      }
      setStatus("success");
      return {
        kind: "accepted",
        meetingId: queued.meeting_id,
        jobId: queued.job_id,
      };
    } catch (requestError) {
      if (
        requestError instanceof DOMException &&
        requestError.name === "AbortError"
      ) {
        return null;
      }
      if (
        requestError instanceof ApiError &&
        (requestError.status === 404 ||
          requestError.code === "meeting_not_found")
      ) {
        setStatus("success");
        return { kind: "missing", meetingId };
      }
      setStatus("error");
      setError(readableRetryError(requestError));
      return null;
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null;
      }
    }
  }, [meetingId]);

  return {
    status,
    error,
    isRetrying: status === "retrying",
    submit,
  };
}
