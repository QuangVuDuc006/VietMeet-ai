import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  archiveMeeting,
  deleteMeeting,
  getMeetingAudioUrl,
  getJobStatus,
  getMeetings,
  getTranscript,
  parseJobStatusResponse,
  parseMeetingListResponse,
  parseMeetingUploadResponse,
  parseTranscriptResponse,
  retryMeeting,
  restoreMeeting,
  updateTranscriptSegment,
  uploadMeeting,
} from "./client";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("API response validation", () => {
  const meetingResponse = {
    id: "meeting-1",
    title: "Weekly sync",
    original_filename: "weekly-sync.wav",
    duration_seconds: 90.5,
    status: "processing",
    current_stage: "speech_to_text",
    progress: 55,
    error_code: null,
    error_message: null,
    segment_count: 0,
    created_at: "2026-07-29T10:00:00Z",
    updated_at: "2026-07-29T10:01:00Z",
    completed_at: null,
    processing_duration_seconds: null,
    archived_at: null,
  };

  it("parses the meeting list contract", () => {
    expect(parseMeetingListResponse([meetingResponse])).toEqual([
      meetingResponse,
    ]);
  });

  it("calls the meeting list endpoint with GET and no cache", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify([meetingResponse]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(getMeetings()).resolves.toEqual([meetingResponse]);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/meetings",
      expect.objectContaining({
        method: "GET",
        cache: "no-store",
      }),
    );
  });

  it("deletes a meeting with the encoded 204 endpoint contract", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(null, { status: 204 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      deleteMeeting("meeting/id", new AbortController().signal),
    ).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/meetings/meeting%2Fid",
      expect.objectContaining({
        method: "DELETE",
        cache: "no-store",
      }),
    );
  });

  it("archives and restores a meeting with encoded endpoint contracts", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({
        meeting_id: "meeting/id",
        archived_at: "2026-07-31T10:00:00Z",
      }), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        meeting_id: "meeting/id",
        archived_at: null,
      }), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(archiveMeeting("meeting/id")).resolves.toMatchObject({
      archived_at: "2026-07-31T10:00:00Z",
    });
    await expect(restoreMeeting("meeting/id")).resolves.toMatchObject({
      archived_at: null,
    });
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/v1/meetings/meeting%2Fid/archive",
      expect.objectContaining({ method: "POST" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/v1/meetings/meeting%2Fid/restore",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("retries a meeting with the encoded 202 endpoint contract", async () => {
    const queued = {
      meeting_id: "meeting/id",
      job_id: "job-2",
      status: "pending",
      stage: "queued",
      progress: 0,
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(queued), {
        status: 202,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      retryMeeting("meeting/id", new AbortController().signal),
    ).resolves.toEqual(queued);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/meetings/meeting%2Fid/retry",
      expect.objectContaining({
        method: "POST",
        cache: "no-store",
      }),
    );
  });

  it("surfaces the backend error from the meeting list request", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "meeting_list_failed",
              message: "The meeting list could not be loaded.",
            },
          }),
          {
            status: 503,
            headers: { "Content-Type": "application/json" },
          },
        ),
      ),
    );

    await expect(getMeetings()).rejects.toMatchObject({
      name: "ApiError",
      status: 503,
      code: "meeting_list_failed",
      message: "The meeting list could not be loaded.",
    });
  });

  it("accepts the frozen HTTP 202 upload response", () => {
    expect(
      parseMeetingUploadResponse({
        meeting_id: "meeting-1",
        job_id: "job-1",
        status: "pending",
        stage: "queued",
        progress: 0,
      }),
    ).toEqual({
      meeting_id: "meeting-1",
      job_id: "job-1",
      status: "pending",
      stage: "queued",
      progress: 0,
    });
  });

  it.each([
    [{ meeting_id: "meeting-1", job_id: "job-1" }],
    [
      {
        meeting_id: "meeting-1",
        job_id: "job-1",
        status: "running",
        stage: "queued",
        progress: 0,
      },
    ],
    [
      {
        meeting_id: "meeting-1",
        job_id: "job-1",
        status: "pending",
        stage: "queued",
        progress: 1,
      },
    ],
  ])("rejects an invalid upload response: %o", (response) => {
    expect(() => parseMeetingUploadResponse(response)).toThrow(ApiError);
  });

  it("rejects an unknown job state and out-of-range progress", () => {
    expect(() =>
      parseJobStatusResponse({
        job_id: "job-1",
        meeting_id: "meeting-1",
        status: "waiting",
        stage: "queued",
        progress: 0,
        error: null,
      }),
    ).toThrow("trạng thái công việc");

    expect(() =>
      parseJobStatusResponse({
        job_id: "job-1",
        meeting_id: "meeting-1",
        status: "running",
        stage: "speech_to_text",
        progress: 101,
        error: null,
      }),
    ).toThrow("0 đến 100");
  });

  it("requires truthful completed and failed terminal states", () => {
    expect(() =>
      parseJobStatusResponse({
        job_id: "job-1",
        meeting_id: "meeting-1",
        status: "completed",
        stage: "transcript_completed",
        progress: 99,
        error: null,
      }),
    ).toThrow("chưa đạt 100");

    expect(() =>
      parseJobStatusResponse({
        job_id: "job-1",
        meeting_id: "meeting-1",
        status: "failed",
        stage: "speech_to_text",
        progress: 60,
        error: null,
      }),
    ).toThrow("thiếu thông tin lỗi");
  });

  it("accepts a no-speech transcript with an empty segment array", () => {
    expect(
      parseTranscriptResponse({
        meeting_id: "meeting-1",
        language: "vi",
        model: "small",
        segments: [],
      }),
    ).toEqual({
      meeting_id: "meeting-1",
      language: "vi",
      model: "small",
      segments: [],
    });
  });

  it("loads a stored meeting transcript from the exact API contract", async () => {
    const transcriptResponse = {
      meeting_id: "meeting-1",
      language: "vi",
      model: "small",
      segments: [],
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(transcriptResponse), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      getTranscript("meeting-1", new AbortController().signal),
    ).resolves.toEqual(transcriptResponse);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/meetings/meeting-1/transcript",
      expect.objectContaining({
        method: "GET",
        cache: "no-store",
      }),
    );
  });

  it("patches one transcript segment and validates edit metadata", async () => {
    const segmentResponse = {
      id: "segment-1",
      sequence_number: 1,
      start_time: 2,
      end_time: 5,
      text: "Nội dung đã sửa.",
      original_text: "Nội dung ban đầu.",
      is_edited: true,
      updated_at: "2026-07-30T09:15:00Z",
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(segmentResponse), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      updateTranscriptSegment(
        "meeting/id",
        "segment/id",
        "Nội dung đã sửa.",
        new AbortController().signal,
      ),
    ).resolves.toEqual(segmentResponse);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/meetings/meeting%2Fid/transcript/segments/segment%2Fid",
      expect.objectContaining({
        method: "PATCH",
        cache: "no-store",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ text: "Nội dung đã sửa." }),
      }),
    );
  });

  it("surfaces the safe backend error from a segment update", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "transcript_text_empty",
              message: "Transcript segment text cannot be empty.",
            },
          }),
          {
            status: 422,
            headers: { "Content-Type": "application/json" },
          },
        ),
      ),
    );

    await expect(
      updateTranscriptSegment(
        "meeting-1",
        "segment-1",
        " ",
        new AbortController().signal,
      ),
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
      code: "transcript_text_empty",
    });
  });

  it("rejects transcript segments without truthful edit metadata", () => {
    expect(() =>
      parseTranscriptResponse({
        meeting_id: "meeting-1",
        language: "vi",
        model: "small",
        segments: [
          {
            id: "segment-1",
            sequence_number: 1,
            start_time: 2,
            end_time: 5,
            text: "Nội dung.",
            original_text: "Nội dung.",
            is_edited: "yes",
            updated_at: "2026-07-30T09:15:00Z",
          },
        ],
      }),
    ).toThrow("is_edited");
  });

  it("builds an encoded streaming URL for stored meeting audio", () => {
    expect(getMeetingAudioUrl("meeting/id")).toBe(
      "/api/v1/meetings/meeting%2Fid/audio",
    );
  });

  it("rejects malformed transcript timestamps", () => {
    expect(() =>
      parseTranscriptResponse({
        meeting_id: "meeting-1",
        language: "vi",
        model: "small",
        segments: [
          {
            id: "segment-1",
            sequence_number: 1,
            start_time: 4,
            end_time: 2,
            text: "Không hợp lệ",
            original_text: "Không hợp lệ",
            is_edited: false,
            updated_at: "2026-07-30T09:00:00Z",
          },
        ],
      }),
    ).toThrow("mốc thời gian");
  });

  it("surfaces the safe backend error envelope from a failed upload", async () => {
    class FakeXmlHttpRequest {
      static current: FakeXmlHttpRequest | null = null;

      status = 0;
      response: unknown = null;
      responseText = "";
      responseType: XMLHttpRequestResponseType = "";
      upload = {
        onprogress: null as ((event: ProgressEvent) => void) | null,
      };
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      onabort: (() => void) | null = null;

      constructor() {
        FakeXmlHttpRequest.current = this;
      }

      open() {}
      setRequestHeader() {}
      send() {}
      abort() {
        this.onabort?.();
      }
    }

    vi.stubGlobal("XMLHttpRequest", FakeXmlHttpRequest);
    const request = uploadMeeting({
      file: new File(["audio"], "interview.wav", { type: "audio/wav" }),
      signal: new AbortController().signal,
      onProgress: vi.fn(),
    });
    const xhr = FakeXmlHttpRequest.current;
    if (!xhr) {
      throw new Error("Expected an XMLHttpRequest instance.");
    }
    xhr.status = 422;
    xhr.response = {
      error: {
        code: "unsupported_audio",
        message: "Tệp âm thanh không được hỗ trợ.",
      },
    };
    xhr.onload?.();

    await expect(request).rejects.toMatchObject({
      name: "ApiError",
      message: "Tệp âm thanh không được hỗ trợ.",
      code: "unsupported_audio",
      status: 422,
    });
  });

  it("turns a stalled status request into a retryable timeout error", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn((_url: string, options: RequestInit) => {
        return new Promise((_resolve, reject) => {
          options.signal?.addEventListener(
            "abort",
            () => reject(new DOMException("Aborted", "AbortError")),
            { once: true },
          );
        });
      }),
    );

    const request = getJobStatus(
      "job-1",
      new AbortController().signal,
    );
    const assertion = expect(request).rejects.toMatchObject({
      name: "ApiError",
      status: null,
    });
    await vi.advanceTimersByTimeAsync(10_000);

    await assertion;
  });
});
