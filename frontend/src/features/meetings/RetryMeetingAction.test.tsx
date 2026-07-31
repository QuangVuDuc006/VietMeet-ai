import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, retryMeeting } from "../../api/client";
import { RetryMeetingAction } from "./RetryMeetingAction";

vi.mock("../../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/client")>();
  return {
    ...actual,
    retryMeeting: vi.fn(),
  };
});

const mockRetryMeeting = vi.mocked(retryMeeting);
const queued = {
  meeting_id: "meeting-1",
  job_id: "job-2",
  status: "pending" as const,
  stage: "queued" as const,
  progress: 0 as const,
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((promiseResolve, promiseReject) => {
    resolve = promiseResolve;
    reject = promiseReject;
  });
  return { promise, resolve, reject };
}

beforeEach(() => {
  mockRetryMeeting.mockReset();
});

describe("RetryMeetingAction", () => {
  it("renders a recovery action with an explanatory label", () => {
    render(
      <RetryMeetingAction
        meetingId="meeting-1"
        onAccepted={vi.fn()}
        onMissing={vi.fn()}
      />,
    );

    expect(
      screen.getByRole("button", { name: "Thử lại xử lý" }),
    ).toBeVisible();
    expect(
      screen.getByText("Đưa lại vào hàng đợi và xử lý từ audio gốc."),
    ).toBeVisible();
  });

  it("shows loading, prevents double submit, and announces acceptance", async () => {
    const user = userEvent.setup();
    const request = deferred<typeof queued>();
    const onAccepted = vi.fn();
    mockRetryMeeting.mockReturnValue(request.promise);
    render(
      <RetryMeetingAction
        meetingId="meeting-1"
        onAccepted={onAccepted}
        onMissing={vi.fn()}
      />,
    );

    const button = screen.getByRole("button", {
      name: "Thử lại xử lý",
    });
    await user.click(button);

    expect(
      screen.getByRole("button", { name: "Đang đưa vào hàng đợi…" }),
    ).toBeDisabled();
    expect(
      screen.getByText("Đang gửi yêu cầu thử lại xử lý."),
    ).toBeInTheDocument();
    button.click();
    expect(mockRetryMeeting).toHaveBeenCalledTimes(1);

    request.resolve(queued);
    await waitFor(() =>
      expect(onAccepted).toHaveBeenCalledWith("meeting-1", "job-2"),
    );
    expect(
      screen.getByText("Đã đưa cuộc họp vào hàng đợi xử lý."),
    ).toBeInTheDocument();
  });

  it("keeps an inline error visible and clears it after a successful retry", async () => {
    const user = userEvent.setup();
    const onAccepted = vi.fn();
    mockRetryMeeting
      .mockRejectedValueOnce(
        new ApiError("Retry failed.", {
          status: 500,
          code: "meeting_retry_failed",
        }),
      )
      .mockResolvedValueOnce(queued);
    render(
      <RetryMeetingAction
        meetingId="meeting-1"
        onAccepted={onAccepted}
        onMissing={vi.fn()}
      />,
    );

    await user.click(
      screen.getByRole("button", { name: "Thử lại xử lý" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Dữ liệu hiện tại vẫn được giữ nguyên",
    );

    await user.click(
      screen.getByRole("button", { name: "Thử lại xử lý" }),
    );
    await waitFor(() =>
      expect(onAccepted).toHaveBeenCalledWith("meeting-1", "job-2"),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(mockRetryMeeting).toHaveBeenCalledTimes(2);
  });

  it("reports a meeting removed elsewhere to the parent", async () => {
    const user = userEvent.setup();
    const onMissing = vi.fn();
    mockRetryMeeting.mockRejectedValue(
      new ApiError("The meeting was not found.", {
        status: 404,
        code: "meeting_not_found",
      }),
    );
    render(
      <RetryMeetingAction
        meetingId="meeting-1"
        onAccepted={vi.fn()}
        onMissing={onMissing}
      />,
    );

    await user.click(
      screen.getByRole("button", { name: "Thử lại xử lý" }),
    );

    await waitFor(() =>
      expect(onMissing).toHaveBeenCalledWith("meeting-1"),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
