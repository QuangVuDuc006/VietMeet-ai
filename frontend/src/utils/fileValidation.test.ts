import { describe, expect, it } from "vitest";

import { MAX_AUDIO_FILE_BYTES, validateAudioFile } from "./fileValidation";

function audioFile(name: string, size = 3): File {
  return new File([new Uint8Array(size)], name, {
    type: "application/octet-stream",
  });
}

describe("validateAudioFile", () => {
  it.each(["interview.wav", "interview.MP3", "interview.m4a"])(
    "accepts a real supported filename: %s",
    (name) => {
      expect(validateAudioFile(audioFile(name))).toEqual({ valid: true });
    },
  );

  it.each(["interview.ogg", "interview.wav.exe", "interview", " "])(
    "rejects unsupported filenames: %s",
    (name) => {
      expect(validateAudioFile(audioFile(name))).toEqual({
        valid: false,
        message: "Chọn tệp âm thanh có định dạng WAV, MP3 hoặc M4A.",
      });
    },
  );

  it("rejects an empty audio file", () => {
    expect(validateAudioFile(audioFile("empty.wav", 0))).toEqual({
      valid: false,
      message: "Tệp âm thanh đang trống. Hãy chọn một tệp khác.",
    });
  });

  it("rejects a file above the configured upload limit", () => {
    const file = audioFile("large.wav");
    Object.defineProperty(file, "size", { value: MAX_AUDIO_FILE_BYTES + 1 });
    expect(validateAudioFile(file)).toMatchObject({
      valid: false,
      message: expect.stringContaining("vượt quá giới hạn"),
    });
  });
});
