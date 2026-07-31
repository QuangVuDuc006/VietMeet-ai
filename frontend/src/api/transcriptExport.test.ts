import { afterEach, describe, expect, it, vi } from "vitest";

import {
  downloadTranscriptExport,
  parseContentDispositionFilename,
} from "./client";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("transcript export download client", () => {
  it("parses safe filenames from Content-Disposition", () => {
    expect(
      parseContentDispositionFilename(
        "attachment; filename*=UTF-8''vietmeet-1234-transcript.srt",
      ),
    ).toBe("vietmeet-1234-transcript.srt");
    expect(
      parseContentDispositionFilename(
        'attachment; filename="..\\secret.txt"',
      ),
    ).toBe(".._secret.txt");
  });

  it("downloads a Blob and falls back when the filename header is missing", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("Xin chào", {
        status: 200,
        headers: { "Content-Type": "text/plain; charset=utf-8" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await downloadTranscriptExport(
      "meeting/id",
      "txt",
      new AbortController().signal,
    );

    expect(result.filename).toBe("vietmeet-meeting-id-transcript.txt");
    expect(await result.blob.text()).toBe("Xin chào");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/meetings/meeting%2Fid/exports/txt",
      expect.objectContaining({
        method: "GET",
        cache: "no-store",
      }),
    );
  });

  it("reads the safe backend error envelope", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "transcript_export_not_ready",
              message: "Only a completed meeting transcript can be exported.",
            },
          }),
          {
            status: 409,
            headers: { "Content-Type": "application/json" },
          },
        ),
      ),
    );

    await expect(
      downloadTranscriptExport("meeting-1", "srt"),
    ).rejects.toMatchObject({
      status: 409,
      code: "transcript_export_not_ready",
    });
  });
});
