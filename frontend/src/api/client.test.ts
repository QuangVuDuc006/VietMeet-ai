import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  getJobStatus,
  parseJobStatusResponse,
  parseMeetingUploadResponse,
  parseTranscriptResponse,
  uploadMeeting,
} from "./client";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("API response validation", () => {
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

  it("rejects malformed transcript timestamps", () => {
    expect(() =>
      parseTranscriptResponse({
        meeting_id: "meeting-1",
        language: "vi",
        model: "small",
        segments: [
          {
            sequence_number: 1,
            start_time: 4,
            end_time: 2,
            text: "Không hợp lệ",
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
