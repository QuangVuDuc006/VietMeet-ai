import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { TranscriptPanel } from "./TranscriptPanel";

const transcript = {
  meeting_id: "meeting-1",
  language: "vi",
  model: "small",
  segments: [
    {
      sequence_number: 1,
      start_time: 12.4,
      end_time: 16.1,
      text: "Xin chào, cảm ơn bạn đã tham gia.",
    },
  ],
};

describe("TranscriptPanel", () => {
  it("seeks the native local audio player when a segment is clicked", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <TranscriptPanel
        audioUrl="blob:vietmeet-audio"
        fileName="interview.wav"
        transcript={transcript}
      />,
    );
    const audio = container.querySelector("audio");
    expect(audio).not.toBeNull();
    Object.defineProperty(audio, "currentTime", {
      configurable: true,
      writable: true,
      value: 0,
    });

    await user.click(
      screen.getByRole("button", {
        name: /Đi đến 00:12.4: Xin chào/,
      }),
    );

    expect(audio?.currentTime).toBe(12.4);
  });

  it("makes transcript segments keyboard operable", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <TranscriptPanel
        audioUrl="blob:vietmeet-audio"
        fileName="interview.wav"
        transcript={transcript}
      />,
    );
    const audio = container.querySelector("audio");
    Object.defineProperty(audio, "currentTime", {
      configurable: true,
      writable: true,
      value: 0,
    });

    const segmentButton = screen.getByRole("button", {
      name: /Đi đến 00:12.4/,
    });
    segmentButton.focus();
    await user.keyboard("{Enter}");

    expect(audio?.currentTime).toBe(12.4);
  });

  it("renders the terminal no-speech state and keeps local playback", () => {
    const { container } = render(
      <TranscriptPanel
        audioUrl="blob:vietmeet-audio"
        fileName="silence.wav"
        transcript={{ ...transcript, segments: [] }}
      />,
    );

    expect(screen.getByText("Không phát hiện lời nói")).toBeInTheDocument();
    expect(container.querySelector("audio")).toHaveAttribute(
      "src",
      "blob:vietmeet-audio",
    );
  });

  it("tracks the active segment from native audio time updates", () => {
    const { container } = render(
      <TranscriptPanel
        audioUrl="blob:vietmeet-audio"
        fileName="interview.wav"
        transcript={transcript}
      />,
    );
    const audio = container.querySelector("audio");
    if (!audio) {
      throw new Error("Expected an audio element.");
    }
    Object.defineProperty(audio, "currentTime", {
      configurable: true,
      writable: true,
      value: 13,
    });
    fireEvent.timeUpdate(audio);

    expect(
      screen.getByRole("button", { name: /Đi đến 00:12.4/ }),
    ).toHaveAttribute("aria-current", "true");
  });
});
