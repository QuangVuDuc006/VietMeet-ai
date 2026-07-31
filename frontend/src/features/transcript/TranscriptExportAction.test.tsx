import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, downloadTranscriptExport } from "../../api/client";
import { TranscriptExportAction } from "./TranscriptExportAction";

vi.mock("../../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/client")>();
  return {
    ...actual,
    downloadTranscriptExport: vi.fn(),
  };
});

const mockDownloadTranscriptExport = vi.mocked(downloadTranscriptExport);

beforeEach(() => {
  mockDownloadTranscriptExport.mockReset();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
});

describe("TranscriptExportAction", () => {
  it("selects formats, downloads the Blob, and revokes its object URL", async () => {
    const user = userEvent.setup();
    mockDownloadTranscriptExport.mockResolvedValue({
      blob: new Blob(["1\n00:00:00,000 --> 00:00:01,000\nNội dung.\n"]),
      filename: "vietmeet-1234-transcript.srt",
    });
    render(
      <TranscriptExportAction meetingId="meeting-1" isAvailable />,
    );

    const selector = screen.getByLabelText("Định dạng xuất");
    await user.selectOptions(selector, "srt");
    await user.click(screen.getByRole("button", { name: "Xuất bản ghi" }));

    await waitFor(() =>
      expect(mockDownloadTranscriptExport).toHaveBeenCalledWith(
        "meeting-1",
        "srt",
        expect.any(AbortSignal),
      ),
    );
    expect(URL.createObjectURL).toHaveBeenCalled();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:vietmeet-test-audio");
    expect(screen.getByText("Đã tải bản ghi SRT.")).toBeVisible();
  });

  it("shows loading feedback and keeps the selector labelled", async () => {
    const user = userEvent.setup();
    let resolveDownload: (value: {
      blob: Blob;
      filename: string;
    }) => void = () => {};
    mockDownloadTranscriptExport.mockReturnValue(
      new Promise((resolve) => {
        resolveDownload = resolve;
      }),
    );
    render(
      <TranscriptExportAction meetingId="meeting-1" isAvailable />,
    );

    const button = screen.getByRole("button", { name: "Xuất bản ghi" });
    await user.click(button);
    expect(screen.getByRole("button", { name: "Đang chuẩn bị…" })).toBeDisabled();
    expect(screen.getByLabelText("Định dạng xuất")).toBeDisabled();

    resolveDownload({
      blob: new Blob(["ok"]),
      filename: "transcript.txt",
    });
    await waitFor(() =>
      expect(screen.getByText("Đã tải bản ghi TXT.")).toBeVisible(),
    );
  });

  it("shows an inline error and allows retry without hiding the action", async () => {
    const user = userEvent.setup();
    mockDownloadTranscriptExport
      .mockRejectedValueOnce(
        new ApiError("Bản ghi chưa hoàn tất.", {
          status: 409,
          code: "transcript_export_not_ready",
        }),
      )
      .mockResolvedValueOnce({
        blob: new Blob(["ok"]),
        filename: "transcript.txt",
      });
    render(
      <TranscriptExportAction meetingId="meeting-1" isAvailable />,
    );

    await user.click(screen.getByRole("button", { name: "Xuất bản ghi" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Bản ghi chưa hoàn tất.",
    );

    await user.click(screen.getByRole("button", { name: "Xuất bản ghi" }));
    await waitFor(() =>
      expect(screen.getByText("Đã tải bản ghi TXT.")).toBeVisible(),
    );
    expect(mockDownloadTranscriptExport).toHaveBeenCalledTimes(2);
  });
});
