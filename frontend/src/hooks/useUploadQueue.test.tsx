import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { uploadMeeting } from "../api/client";
import { useUploadQueue } from "./useUploadQueue";

vi.mock("../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../api/client")>();
  return { ...original, uploadMeeting: vi.fn() };
});

const mockUploadMeeting = vi.mocked(uploadMeeting);

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((promiseResolve, promiseReject) => {
    resolve = promiseResolve;
    reject = promiseReject;
  });
  return { promise, resolve, reject };
}

beforeEach(() => mockUploadMeeting.mockReset());

describe("useUploadQueue", () => {
  it("uploads at most two files concurrently and starts the next automatically", async () => {
    const requests = [deferred<any>(), deferred<any>(), deferred<any>()];
    mockUploadMeeting
      .mockImplementationOnce(() => requests[0].promise)
      .mockImplementationOnce(() => requests[1].promise)
      .mockImplementationOnce(() => requests[2].promise);
    const onQueued = vi.fn();
    const { result } = renderHook(() => useUploadQueue({ concurrency: 2, onQueued }));
    const files = ["one.wav", "two.wav", "three.wav"].map(
      (name) => new File([name], name, { type: "audio/wav" }),
    );

    act(() => result.current.enqueue(files.map((file) => ({ file }))));
    await waitFor(() => expect(mockUploadMeeting).toHaveBeenCalledTimes(2));
    expect(result.current.items.filter((item) => item.status === "waiting")).toHaveLength(1);

    await act(async () => {
      requests[0].resolve({ meeting_id: "meeting-1", job_id: "job-1", status: "pending", stage: "queued", progress: 0 });
      await requests[0].promise;
    });
    await waitFor(() => expect(mockUploadMeeting).toHaveBeenCalledTimes(3));

    await act(async () => {
      requests[1].resolve({ meeting_id: "meeting-2", job_id: "job-2", status: "pending", stage: "queued", progress: 0 });
      requests[2].resolve({ meeting_id: "meeting-3", job_id: "job-3", status: "pending", stage: "queued", progress: 0 });
      await Promise.all([requests[1].promise, requests[2].promise]);
    });
    await waitFor(() => expect(result.current.items.every((item) => item.status === "queued")).toBe(true));
    expect(onQueued).toHaveBeenCalledTimes(3);
  });
});
