import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useTerminalMeetingRefresh } from "./DashboardPage";

describe("useTerminalMeetingRefresh", () => {
  it("refetches meeting history when an uploaded job completes", async () => {
    const refetch = vi.fn(async () => undefined);
    const { rerender } = renderHook(
      ({
        phase,
        jobStatus,
      }: {
        phase: "processing" | "loading-transcript";
        jobStatus: "running" | "completed";
      }) => useTerminalMeetingRefresh(phase, jobStatus, refetch),
      {
        initialProps: {
          phase: "processing",
          jobStatus: "running",
        },
      },
    );

    expect(refetch).not.toHaveBeenCalled();
    rerender({
      phase: "loading-transcript",
      jobStatus: "completed",
    });

    await waitFor(() => expect(refetch).toHaveBeenCalledTimes(1));
  });

  it("refetches meeting history when transcription fails", async () => {
    const refetch = vi.fn(async () => undefined);

    renderHook(() =>
      useTerminalMeetingRefresh("failed", "failed", refetch),
    );

    await waitFor(() => expect(refetch).toHaveBeenCalledTimes(1));
  });
});
