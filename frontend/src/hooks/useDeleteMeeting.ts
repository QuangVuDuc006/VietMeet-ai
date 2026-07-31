import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, deleteMeeting } from "../api/client";

type DeleteMeetingStatus = "idle" | "deleting" | "error" | "success";

export interface DeleteMeetingResult {
  meetingId: string;
  wasAlreadyDeleted: boolean;
}

function readableDeleteError(error: unknown): string {
  if (
    error instanceof ApiError &&
    (error.status === 409 || error.code === "meeting_deletion_in_progress")
  ) {
    return "Cuộc họp đang được xử lý. Hãy chờ xử lý kết thúc rồi thử lại.";
  }
  if (
    error instanceof ApiError &&
    (error.code === "meeting_storage_cleanup_failed" ||
      error.code === "meeting_storage_reference_invalid")
  ) {
    return "Không thể dọn dẹp tệp trên máy. Dữ liệu cuộc họp vẫn được giữ nguyên; hãy kiểm tra quyền truy cập và thử lại.";
  }
  if (error instanceof ApiError && error.message.trim()) {
    return error.message;
  }
  return "Máy chủ chưa thể hoàn tất yêu cầu. Dữ liệu vẫn được giữ nguyên; vui lòng thử lại.";
}

export function useDeleteMeeting(meetingId: string) {
  const [status, setStatus] = useState<DeleteMeetingStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      controllerRef.current?.abort();
      controllerRef.current = null;
    },
    [meetingId],
  );

  const reset = useCallback(() => {
    if (controllerRef.current === null) {
      setStatus("idle");
      setError(null);
    }
  }, []);

  const submit = useCallback(async (): Promise<DeleteMeetingResult | null> => {
    if (controllerRef.current !== null) {
      return null;
    }

    const controller = new AbortController();
    controllerRef.current = controller;
    setStatus("deleting");
    setError(null);

    try {
      await deleteMeeting(meetingId, controller.signal);
      if (controllerRef.current !== controller) {
        return null;
      }
      setStatus("success");
      return { meetingId, wasAlreadyDeleted: false };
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
        return { meetingId, wasAlreadyDeleted: true };
      }
      setStatus("error");
      setError(readableDeleteError(requestError));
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
    isDeleting: status === "deleting",
    submit,
    reset,
  };
}

