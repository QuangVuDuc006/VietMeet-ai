import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, deleteMeeting } from "../../api/client";
import { DeleteMeetingDialog } from "./DeleteMeetingDialog";

vi.mock("../../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/client")>();
  return {
    ...actual,
    deleteMeeting: vi.fn(),
  };
});

const mockDeleteMeeting = vi.mocked(deleteMeeting);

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
  mockDeleteMeeting.mockReset();
});

describe("DeleteMeetingDialog", () => {
  it("renders a secondary delete action and can cancel without a request", async () => {
    const user = userEvent.setup();
    const onDeleted = vi.fn();
    render(
      <DeleteMeetingDialog meetingId="meeting-1" onDeleted={onDeleted} />,
    );

    await user.click(screen.getByRole("button", { name: "Xóa cuộc họp" }));
    expect(
      screen.getByRole("heading", { name: "Xóa cuộc họp này?" }),
    ).toBeVisible();
    expect(
      screen.getByText(/Audio, bản ghi, dữ liệu đã chỉnh sửa/),
    ).toBeVisible();
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Hủy",
      }),
    );

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(mockDeleteMeeting).not.toHaveBeenCalled();
    expect(onDeleted).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: "Xóa cuộc họp" }),
    ).toHaveFocus();
  });

  it("shows deleting state, blocks double submit, and reports success", async () => {
    const user = userEvent.setup();
    const request = deferred<void>();
    const onDeleted = vi.fn();
    mockDeleteMeeting.mockReturnValue(request.promise);
    render(
      <DeleteMeetingDialog meetingId="meeting-1" onDeleted={onDeleted} />,
    );

    await user.click(screen.getByRole("button", { name: "Xóa cuộc họp" }));
    const dialog = screen.getByRole("dialog");
    const confirm = within(dialog).getByRole("button", {
      name: "Xóa cuộc họp",
    });
    await user.click(confirm);

    expect(
      within(dialog).getByRole("button", { name: "Đang xóa…" }),
    ).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Hủy" })).toBeDisabled();
    expect(mockDeleteMeeting).toHaveBeenCalledTimes(1);
    confirm.click();
    expect(mockDeleteMeeting).toHaveBeenCalledTimes(1);

    request.resolve();
    await waitFor(() =>
      expect(onDeleted).toHaveBeenCalledWith("meeting-1", false),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps the dialog open after an error and allows retry", async () => {
    const user = userEvent.setup();
    const onDeleted = vi.fn();
    mockDeleteMeeting
      .mockRejectedValueOnce(
        new ApiError("The meeting files could not be removed.", {
          status: 500,
          code: "meeting_storage_cleanup_failed",
        }),
      )
      .mockResolvedValueOnce();
    render(
      <DeleteMeetingDialog meetingId="meeting-1" onDeleted={onDeleted} />,
    );

    await user.click(screen.getByRole("button", { name: "Xóa cuộc họp" }));
    const dialog = screen.getByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", { name: "Xóa cuộc họp" }),
    );

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Dữ liệu cuộc họp vẫn được giữ nguyên",
    );
    expect(dialog).toBeInTheDocument();
    await user.click(
      within(dialog).getByRole("button", { name: "Xóa cuộc họp" }),
    );

    await waitFor(() =>
      expect(onDeleted).toHaveBeenCalledWith("meeting-1", false),
    );
    expect(mockDeleteMeeting).toHaveBeenCalledTimes(2);
  });

  it("treats a 404 as an already-removed success", async () => {
    const user = userEvent.setup();
    const onDeleted = vi.fn();
    mockDeleteMeeting.mockRejectedValue(
      new ApiError("The meeting was not found.", {
        status: 404,
        code: "meeting_not_found",
      }),
    );
    render(
      <DeleteMeetingDialog meetingId="meeting-1" onDeleted={onDeleted} />,
    );

    await user.click(screen.getByRole("button", { name: "Xóa cuộc họp" }));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Xóa cuộc họp",
      }),
    );

    await waitFor(() =>
      expect(onDeleted).toHaveBeenCalledWith("meeting-1", true),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

