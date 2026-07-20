import { describe, expect, it } from "vitest";

import { validateAudioFile } from "./fileValidation";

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
});
