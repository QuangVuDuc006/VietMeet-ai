import { useCallback, useEffect, useRef } from "react";

import { ApiError, updateTranscriptSegment } from "../api/client";
import type { TranscriptSegment } from "../types/api";

export function useUpdateTranscriptSegment(
  meetingId: string,
  onUpdated: (segment: TranscriptSegment) => void,
) {
  const requestControllerRef = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      requestControllerRef.current?.abort();
      requestControllerRef.current = null;
    },
    [meetingId],
  );

  const saveSegment = useCallback(
    async (segmentId: string, text: string): Promise<TranscriptSegment> => {
      if (requestControllerRef.current !== null) {
        throw new ApiError("Một phân đoạn khác đang được lưu.");
      }

      const controller = new AbortController();
      requestControllerRef.current = controller;
      try {
        const updatedSegment = await updateTranscriptSegment(
          meetingId,
          segmentId,
          text,
          controller.signal,
        );
        if (requestControllerRef.current === controller) {
          onUpdated(updatedSegment);
        }
        return updatedSegment;
      } finally {
        if (requestControllerRef.current === controller) {
          requestControllerRef.current = null;
        }
      }
    },
    [meetingId, onUpdated],
  );

  return { saveSegment };
}
