import { describe, expect, it } from "vitest";

import type { TranscriptSegment } from "../../types/api";
import {
  findTranscriptMatches,
  normalizeTranscriptQuery,
} from "./transcriptSearchLogic";

const segments: TranscriptSegment[] = [
  {
    id: "segment-1",
    sequence_number: 1,
    start_time: 2,
    end_time: 5,
    text: "Kế hoạch quý cần kế hoạch quý rõ ràng.",
    original_text: "Kế hoạch quý cần kế hoạch quý rõ ràng.",
    is_edited: false,
    updated_at: "2026-07-30T09:00:00Z",
  },
  {
    id: "segment-2",
    sequence_number: 2,
    start_time: 5,
    end_time: 9,
    text: "HỌP về kế hoạch quý tiếp theo.",
    original_text: "HỌP về kế hoạch quý tiếp theo.",
    is_edited: false,
    updated_at: "2026-07-30T09:00:00Z",
  },
];

describe("transcriptSearch", () => {
  it("treats empty and whitespace-only queries as empty", () => {
    expect(normalizeTranscriptQuery("")).toBe("");
    expect(normalizeTranscriptQuery("   \n\t ")).toBe("");
    expect(findTranscriptMatches(segments, "")).toEqual([]);
    expect(findTranscriptMatches(segments, "   ")).toEqual([]);
  });

  it("matches case-insensitively", () => {
    const matches = findTranscriptMatches(segments, "họp");

    expect(matches).toHaveLength(1);
    expect(matches[0]).toMatchObject({
      segmentIndex: 1,
      segmentSequenceNumber: 2,
      start: 0,
      end: 3,
      startTime: 5,
    });
  });

  it("matches a trimmed Vietnamese phrase while preserving accents", () => {
    const matches = findTranscriptMatches(
      segments,
      "  KẾ HOẠCH QUÝ  ",
    );

    expect(matches).toHaveLength(3);
    expect(matches.map((match) => match.startTime)).toEqual([2, 2, 5]);
  });

  it("counts every occurrence in the same segment", () => {
    const matches = findTranscriptMatches(
      [segments[0]],
      "kế hoạch quý",
    );

    expect(matches).toHaveLength(2);
    expect(matches.map((match) => match.occurrenceIndex)).toEqual([0, 1]);
    expect(matches.map((match) => [match.start, match.end])).toEqual([
      [0, 12],
      [17, 29],
    ]);
  });

  it("keeps matches ordered across multiple segments", () => {
    const matches = findTranscriptMatches(segments, "kế hoạch quý");

    expect(matches.map((match) => match.matchIndex)).toEqual([0, 1, 2]);
    expect(matches.map((match) => match.segmentIndex)).toEqual([0, 0, 1]);
  });

  it("returns no matches when the phrase is absent", () => {
    expect(findTranscriptMatches(segments, "ngân sách")).toEqual([]);
  });

  it("does not mutate the original transcript segments", () => {
    const before = structuredClone(segments);

    findTranscriptMatches(segments, "kế hoạch quý");

    expect(segments).toEqual(before);
  });
});
