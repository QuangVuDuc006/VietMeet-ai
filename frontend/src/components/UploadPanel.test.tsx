import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { UploadPanel } from "./UploadPanel";

describe("UploadPanel", () => {
  it("keeps the existing file selection and submit flow working", async () => {
    const user = userEvent.setup();
    const onStart = vi.fn();
    const { container } = render(<UploadPanel onStart={onStart} />);
    const fileInput = container.querySelector<HTMLInputElement>(
      'input[type="file"]',
    );
    if (!fileInput) {
      throw new Error("Expected the audio file input.");
    }
    const file = new File(["audio"], "hop-nhom.wav", {
      type: "audio/wav",
    });

    fireEvent.change(fileInput, { target: { files: [file] } });
    await user.type(
      screen.getByRole("textbox", { name: "Tên cuộc họp" }),
      "Họp nhóm",
    );
    await user.click(screen.getByRole("button", { name: "Tạo bản ghi" }));

    expect(onStart).toHaveBeenCalledWith([{ file, title: "Họp nhóm" }]);
  });

  it("accepts drag and drop and prevents duplicate submit clicks", async () => {
    const user = userEvent.setup();
    const onStart = vi.fn();
    render(<UploadPanel onStart={onStart} />);
    const file = new File(["audio"], "daily-sync.mp3", { type: "audio/mpeg" });
    const dropZone = screen.getByText(/Chọn hoặc kéo thả nhiều tệp âm thanh/).closest("label");
    if (!dropZone) throw new Error("Expected the upload drop zone.");

    fireEvent.drop(dropZone, { dataTransfer: { files: [file] } });
    const submit = screen.getByRole("button", { name: "Tạo bản ghi" });
    await user.dblClick(submit);

    expect(onStart).toHaveBeenCalledTimes(1);
    expect(onStart).toHaveBeenCalledWith([{ file }]);
  });

  it("queues multiple valid files and leaves their titles derived from filenames", async () => {
    const user = userEvent.setup();
    const onStart = vi.fn();
    const { container } = render(<UploadPanel onStart={onStart} />);
    const fileInput = container.querySelector<HTMLInputElement>('input[type="file"]');
    if (!fileInput) throw new Error("Expected the audio file input.");
    const first = new File(["one"], "one.wav", { type: "audio/wav" });
    const second = new File(["two"], "two.mp3", { type: "audio/mpeg" });

    fireEvent.change(fileInput, { target: { files: [first, second] } });
    expect(screen.getByRole("textbox", { name: "Tên cuộc họp" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Tạo 2 bản ghi" }));

    expect(onStart).toHaveBeenCalledWith([{ file: first }, { file: second }]);
  });
});
