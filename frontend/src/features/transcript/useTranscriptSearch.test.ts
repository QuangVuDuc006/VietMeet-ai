import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { TranscriptSegment } from "../../types/api";
import { useTranscriptSearch } from "./useTranscriptSearch";

const segments: TranscriptSegment[] = [
  {
    id: "segment-1",
    sequence_number: 1,
    start_time: 2,
    end_time: 5,
    text: "họp rồi họp",
    original_text: "họp rồi họp",
    is_edited: false,
    updated_at: "2026-07-30T09:00:00Z",
  },
  {
    id: "segment-2",
    sequence_number: 2,
    start_time: 8,
    end_time: 12,
    text: "họp tiếp",
    original_text: "họp tiếp",
    is_edited: false,
    updated_at: "2026-07-30T09:00:00Z",
  },
];

describe("useTranscriptSearch", () => {
  it("selects next and previous occurrences", () => {
    const { result } = renderHook(() => useTranscriptSearch(segments));

    act(() => result.current.setQuery("họp"));
    expect(result.current.selectedMatchIndex).toBe(0);

    act(() => {
      expect(result.current.selectNext()?.matchIndex).toBe(1);
    });
    expect(result.current.selectedMatchIndex).toBe(1);

    act(() => {
      expect(result.current.selectPrevious()?.matchIndex).toBe(0);
    });
    expect(result.current.selectedMatchIndex).toBe(0);
  });

  it("wraps next from the last result to the first", () => {
    const { result } = renderHook(() => useTranscriptSearch(segments));

    act(() => result.current.setQuery("họp"));
    act(() => {
      result.current.selectMatch(2);
    });
    act(() => {
      expect(result.current.selectNext()?.matchIndex).toBe(0);
    });

    expect(result.current.selectedMatchIndex).toBe(0);
  });

  it("wraps previous from the first result to the last", () => {
    const { result } = renderHook(() => useTranscriptSearch(segments));

    act(() => result.current.setQuery("họp"));
    act(() => {
      expect(result.current.selectPrevious()?.matchIndex).toBe(2);
    });

    expect(result.current.selectedMatchIndex).toBe(2);
  });

  it("resets selection when the query changes", () => {
    const { result } = renderHook(() => useTranscriptSearch(segments));

    act(() => result.current.setQuery("họp"));
    act(() => {
      result.current.selectMatch(2);
    });
    act(() => result.current.setQuery("họp tiếp"));

    expect(result.current.matches).toHaveLength(1);
    expect(result.current.selectedMatchIndex).toBe(0);
  });

  it("uses null selection for no results and clears the query", () => {
    const { result } = renderHook(() => useTranscriptSearch(segments));

    act(() => result.current.setQuery("không có"));
    expect(result.current.selectedMatchIndex).toBeNull();
    expect(result.current.selectedMatch).toBeNull();

    act(() => result.current.clear());
    expect(result.current.query).toBe("");
    expect(result.current.matches).toEqual([]);
    expect(result.current.selectedMatchIndex).toBeNull();
  });
});
