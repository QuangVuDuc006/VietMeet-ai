import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, getMeetings } from "../api/client";
import type { MeetingSummary } from "../types/api";

function readableError(error: unknown): string {
  if (error instanceof ApiError && error.message.trim() !== "") {
    return error.message;
  }
  if (error instanceof Error && error.message.trim() !== "") {
    if (error instanceof TypeError || /fetch|network|connect/i.test(error.message)) {
      return "Không thể kết nối dịch vụ VietMeet. Hãy kiểm tra backend tại cổng 8000 rồi thử lại.";
    }
    return error.message;
  }
  return "Không thể tải danh sách cuộc họp.";
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

export function useMeetings() {
  const [meetings, setMeetings] = useState<MeetingSummary[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const requestControllerRef = useRef<AbortController | null>(null);
  const removedMeetingIdsRef = useRef(new Set<string>());

  const refetch = useCallback(async (): Promise<void> => {
    requestControllerRef.current?.abort();
    const controller = new AbortController();
    requestControllerRef.current = controller;
    setIsLoading(true);
    setError(null);

    try {
      const nextMeetings = await getMeetings(controller.signal, {
        includeArchived: true,
      });
      if (requestControllerRef.current !== controller) {
        return;
      }
      setMeetings(
        nextMeetings.filter(
          (meeting) => !removedMeetingIdsRef.current.has(meeting.id),
        ),
      );
    } catch (requestError) {
      if (
        requestControllerRef.current !== controller ||
        isAbortError(requestError)
      ) {
        return;
      }
      setError(readableError(requestError));
    } finally {
      if (requestControllerRef.current === controller) {
        requestControllerRef.current = null;
        setIsLoading(false);
      }
    }
  }, []);

  const removeMeeting = useCallback((meetingId: string): void => {
    removedMeetingIdsRef.current.add(meetingId);
    setMeetings((currentMeetings) =>
      currentMeetings.filter((meeting) => meeting.id !== meetingId),
    );
  }, []);

  const markMeetingRetryAccepted = useCallback((meetingId: string): void => {
    setMeetings((currentMeetings) =>
      currentMeetings.map((meeting) =>
        meeting.id === meetingId
          ? {
              ...meeting,
              status: "pending",
              current_stage: "queued",
              progress: 0,
              error_code: null,
              error_message: null,
              segment_count: 0,
              completed_at: null,
              processing_duration_seconds: null,
            }
          : meeting,
      ),
    );
  }, []);

  const markMeetingArchived = useCallback(
    (meetingId: string, archivedAt: string): void => {
      setMeetings((currentMeetings) =>
        currentMeetings.map((meeting) =>
          meeting.id === meetingId
            ? { ...meeting, archived_at: archivedAt }
            : meeting,
        ),
      );
    },
    [],
  );

  const markMeetingRestored = useCallback((meetingId: string): void => {
    setMeetings((currentMeetings) =>
      currentMeetings.map((meeting) =>
        meeting.id === meetingId ? { ...meeting, archived_at: null } : meeting,
      ),
    );
  }, []);

  useEffect(() => {
    void refetch();
    return () => {
      requestControllerRef.current?.abort();
      requestControllerRef.current = null;
    };
  }, [refetch]);

  useEffect(() => {
    const hasActiveMeeting = meetings.some(
      (meeting) => meeting.status === "pending" || meeting.status === "processing",
    );
    if (!hasActiveMeeting || error) {
      return;
    }
    const timeout = window.setTimeout(() => {
      if (document.visibilityState !== "hidden") {
        void refetch();
      }
    }, 3_000);
    return () => window.clearTimeout(timeout);
  }, [error, meetings, refetch]);

  return {
    meetings,
    isLoading,
    error,
    refetch,
    removeMeeting,
    markMeetingRetryAccepted,
    markMeetingArchived,
    markMeetingRestored,
  };
}
