import { useState } from "react";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type {
  TranscriptResponse,
  TranscriptSegment,
} from "../../types/api";
import { TranscriptPlayback } from "./TranscriptPlayback";

const firstSegment: TranscriptSegment = {
  id: "segment-1",
  sequence_number: 1,
  start_time: 2,
  end_time: 5,
  text: "Nội dung ban đầu.",
  original_text: "Nội dung ban đầu.",
  is_edited: false,
  updated_at: "2026-07-30T09:00:00Z",
};

const secondSegment: TranscriptSegment = {
  id: "segment-2",
  sequence_number: 2,
  start_time: 5,
  end_time: 9,
  text: "Thảo luận kế hoạch.",
  original_text: "Thảo luận kế hoạch.",
  is_edited: false,
  updated_at: "2026-07-30T09:00:00Z",
};

const initialTranscript: TranscriptResponse = {
  meeting_id: "meeting-1",
  language: "vi",
  model: "small",
  segments: [firstSegment, secondSegment],
};

interface HarnessProps {
  update: (
    segmentId: string,
    text: string,
  ) => Promise<TranscriptSegment>;
}

function Harness({ update }: HarnessProps) {
  const [transcript, setTranscript] = useState(initialTranscript);

  const updateAndApply = async (segmentId: string, text: string) => {
    const updatedSegment = await update(segmentId, text);
    setTranscript((current) => ({
      ...current,
      segments: current.segments.map((segment) =>
        segment.id === updatedSegment.id ? updatedSegment : segment,
      ),
    }));
    return updatedSegment;
  };

  return (
    <TranscriptPlayback
      audioUrl="/api/v1/meetings/meeting-1/audio"
      fileName="meeting.wav"
      transcript={transcript}
      enableSearch
      onUpdateSegment={updateAndApply}
    />
  );
}

function editedFirstSegment(text = "Nội dung mới."): TranscriptSegment {
  return {
    ...firstSegment,
    text,
    is_edited: text !== firstSegment.original_text,
    updated_at: "2026-07-30T09:05:00Z",
  };
}

describe("TranscriptPlayback editing", () => {
  it("opens one focused editor and disables saving without a change", async () => {
    const user = userEvent.setup();
    render(<Harness update={vi.fn()} />);

    await user.click(
      screen.getByRole("button", {
        name: "Chỉnh sửa phân đoạn tại 00:02.0",
      }),
    );

    const editor = screen.getByRole("textbox", {
      name: "Nội dung phân đoạn",
    });
    expect(editor).toHaveFocus();
    expect(editor).toHaveValue(firstSegment.text);
    expect(
      screen.getByRole("button", { name: "Lưu thay đổi" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", {
        name: "Chỉnh sửa phân đoạn tại 00:05.0",
      }),
    ).toBeDisabled();
  });

  it("saves with Ctrl+Enter and returns focus to the same edit action", async () => {
    const user = userEvent.setup();
    const update = vi.fn().mockResolvedValue(editedFirstSegment());
    render(<Harness update={update} />);
    await user.click(
      screen.getByRole("button", {
        name: "Chỉnh sửa phân đoạn tại 00:02.0",
      }),
    );
    const editor = screen.getByRole("textbox", {
      name: "Nội dung phân đoạn",
    });

    await user.clear(editor);
    await user.type(editor, "Nội dung mới.");
    await user.keyboard("{Control>}{Enter}{/Control}");

    await waitFor(() => {
      expect(screen.getByText("Nội dung mới.")).toBeVisible();
    });
    expect(update).toHaveBeenCalledWith("segment-1", "Nội dung mới.");
    expect(screen.getByText("Đã lưu")).toBeVisible();
    await waitFor(() =>
      expect(
        screen.getByRole("button", {
          name: "Chỉnh sửa phân đoạn tại 00:02.0",
        }),
      ).toHaveFocus(),
    );
  });

  it("requires a second Escape before discarding unsaved text", async () => {
    const user = userEvent.setup();
    const update = vi.fn();
    render(<Harness update={update} />);
    await user.click(
      screen.getByRole("button", {
        name: "Chỉnh sửa phân đoạn tại 00:02.0",
      }),
    );
    const editor = screen.getByRole("textbox", {
      name: "Nội dung phân đoạn",
    });
    await user.type(editor, " Bổ sung");

    await user.keyboard("{Escape}");
    expect(
      screen.getByText("Nhấn Escape lần nữa để hủy thay đổi chưa lưu."),
    ).toBeVisible();
    expect(editor).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(
      screen.queryByRole("textbox", { name: "Nội dung phân đoạn" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(firstSegment.text)).toBeVisible();
    expect(update).not.toHaveBeenCalled();
  });

  it("keeps the draft after an error and succeeds on retry", async () => {
    const user = userEvent.setup();
    const update = vi
      .fn()
      .mockRejectedValueOnce(new Error("Máy chủ tạm thời không phản hồi."))
      .mockResolvedValueOnce(editedFirstSegment());
    render(<Harness update={update} />);
    await user.click(
      screen.getByRole("button", {
        name: "Chỉnh sửa phân đoạn tại 00:02.0",
      }),
    );
    const editor = screen.getByRole("textbox", {
      name: "Nội dung phân đoạn",
    });
    await user.clear(editor);
    await user.type(editor, "Nội dung mới.");
    await user.click(
      screen.getByRole("button", { name: "Lưu thay đổi" }),
    );

    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent("Nội dung bạn nhập vẫn được giữ lại.");
    expect(editor).toHaveValue("Nội dung mới.");
    await user.click(
      screen.getByRole("button", { name: "Thử lưu lại" }),
    );

    expect(await screen.findByText("Đã lưu")).toBeVisible();
    expect(update).toHaveBeenCalledTimes(2);
  });

  it("shows a non-destructive saving state until the request completes", async () => {
    const user = userEvent.setup();
    let resolveUpdate!: (segment: TranscriptSegment) => void;
    const pendingUpdate = new Promise<TranscriptSegment>((resolve) => {
      resolveUpdate = resolve;
    });
    const update = vi.fn().mockReturnValue(pendingUpdate);
    render(<Harness update={update} />);
    await user.click(
      screen.getByRole("button", {
        name: "Chỉnh sửa phân đoạn tại 00:02.0",
      }),
    );
    const editor = screen.getByRole("textbox", {
      name: "Nội dung phân đoạn",
    });
    await user.clear(editor);
    await user.type(editor, "Nội dung mới.");
    await user.click(
      screen.getByRole("button", { name: "Lưu thay đổi" }),
    );

    expect(
      screen.getByRole("button", { name: "Đang lưu" }),
    ).toBeDisabled();
    expect(editor).toHaveValue("Nội dung mới.");
    expect(screen.getByText("Đang lưu thay đổi…")).toBeVisible();

    await act(async () => {
      resolveUpdate(editedFirstSegment());
      await pendingUpdate;
    });
    expect(await screen.findByText("Đã lưu")).toBeVisible();
  });

  it("validates blank text before sending a request", async () => {
    const user = userEvent.setup();
    const update = vi.fn();
    render(<Harness update={update} />);
    await user.click(
      screen.getByRole("button", {
        name: "Chỉnh sửa phân đoạn tại 00:02.0",
      }),
    );
    const editor = screen.getByRole("textbox", {
      name: "Nội dung phân đoạn",
    });
    await user.clear(editor);

    expect(
      screen.getByRole("alert"),
    ).toHaveTextContent("không được để trống");
    expect(
      screen.getByRole("button", { name: "Lưu thay đổi" }),
    ).toBeDisabled();
    expect(update).not.toHaveBeenCalled();
  });

  it("updates search locally without changing audio state or timestamps", async () => {
    const user = userEvent.setup();
    const update = vi.fn().mockResolvedValue(editedFirstSegment());
    const { container } = render(<Harness update={update} />);
    const audio = container.querySelector("audio");
    if (!audio) {
      throw new Error("Expected the meeting audio player.");
    }
    Object.defineProperty(audio, "currentTime", {
      configurable: true,
      writable: true,
      value: 3.25,
    });
    const play = vi.spyOn(audio, "play");
    const pause = vi.spyOn(audio, "pause");
    const search = screen.getByRole("searchbox", {
      name: "Tìm trong bản ghi",
    });
    await user.type(search, "ban đầu");
    expect(screen.getByText("1 / 1")).toBeVisible();

    await user.click(
      screen.getByRole("button", {
        name: "Chỉnh sửa phân đoạn tại 00:02.0",
      }),
    );
    const editor = screen.getByRole("textbox", {
      name: "Nội dung phân đoạn",
    });
    await user.clear(editor);
    await user.type(editor, "Nội dung mới.");
    await user.click(
      screen.getByRole("button", { name: "Lưu thay đổi" }),
    );

    expect(
      await screen.findByText(
        "Không tìm thấy kết quả. Thử từ hoặc cụm từ khác.",
      ),
    ).toBeVisible();
    await user.clear(search);
    await user.type(search, "nội dung mới");
    expect(screen.getByText("1 / 1")).toBeVisible();
    expect(audio.currentTime).toBe(3.25);
    expect(play).not.toHaveBeenCalled();
    expect(pause).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: /Đi đến 00:02.0/ }),
    ).toBeVisible();
  });

  it("keeps timestamp seeking available inside the editor", async () => {
    const user = userEvent.setup();
    const { container } = render(<Harness update={vi.fn()} />);
    const audio = container.querySelector("audio");
    if (!audio) {
      throw new Error("Expected the meeting audio player.");
    }
    Object.defineProperty(audio, "currentTime", {
      configurable: true,
      writable: true,
      value: 0,
    });
    await user.click(
      screen.getByRole("button", {
        name: "Chỉnh sửa phân đoạn tại 00:02.0",
      }),
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Đi đến 00:02.0" }),
    );

    expect(audio.currentTime).toBe(2);
  });
});
