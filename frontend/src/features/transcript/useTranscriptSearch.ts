import { useCallback, useMemo, useState } from "react";

import type { TranscriptSegment } from "../../types/api";
import {
  findTranscriptMatches,
  normalizeTranscriptQuery,
  type TranscriptSearchMatch,
} from "./transcriptSearchLogic";

export interface TranscriptSearchState {
  query: string;
  normalizedQuery: string;
  matches: TranscriptSearchMatch[];
  selectedMatchIndex: number | null;
  selectedMatch: TranscriptSearchMatch | null;
  setQuery: (query: string) => void;
  clear: () => void;
  selectNext: () => TranscriptSearchMatch | null;
  selectPrevious: () => TranscriptSearchMatch | null;
  selectMatch: (matchIndex: number) => TranscriptSearchMatch | null;
}

export function useTranscriptSearch(
  segments: readonly TranscriptSegment[],
): TranscriptSearchState {
  const [query, setQueryState] = useState("");
  const [requestedMatchIndex, setRequestedMatchIndex] = useState<number | null>(
    null,
  );
  const normalizedQuery = useMemo(
    () => normalizeTranscriptQuery(query),
    [query],
  );
  const matches = useMemo(
    () => findTranscriptMatches(segments, query),
    [query, segments],
  );
  const selectedMatchIndex =
    matches.length === 0
      ? null
      : Math.min(requestedMatchIndex ?? 0, matches.length - 1);
  const selectedMatch =
    selectedMatchIndex === null ? null : matches[selectedMatchIndex];

  const setQuery = useCallback((nextQuery: string) => {
    setQueryState(nextQuery);
    setRequestedMatchIndex(
      normalizeTranscriptQuery(nextQuery) ? 0 : null,
    );
  }, []);

  const clear = useCallback(() => {
    setQueryState("");
    setRequestedMatchIndex(null);
  }, []);

  const selectNext = useCallback(() => {
    if (matches.length === 0) {
      setRequestedMatchIndex(null);
      return null;
    }

    const nextIndex =
      selectedMatchIndex === null
        ? 0
        : (selectedMatchIndex + 1) % matches.length;
    setRequestedMatchIndex(nextIndex);
    return matches[nextIndex];
  }, [matches, selectedMatchIndex]);

  const selectPrevious = useCallback(() => {
    if (matches.length === 0) {
      setRequestedMatchIndex(null);
      return null;
    }

    const previousIndex =
      selectedMatchIndex === null
        ? matches.length - 1
        : (selectedMatchIndex - 1 + matches.length) % matches.length;
    setRequestedMatchIndex(previousIndex);
    return matches[previousIndex];
  }, [matches, selectedMatchIndex]);

  const selectMatch = useCallback(
    (matchIndex: number) => {
      const match = matches[matchIndex];
      if (!match) {
        return null;
      }

      setRequestedMatchIndex(matchIndex);
      return match;
    },
    [matches],
  );

  return {
    query,
    normalizedQuery,
    matches,
    selectedMatchIndex,
    selectedMatch,
    setQuery,
    clear,
    selectNext,
    selectPrevious,
    selectMatch,
  };
}
