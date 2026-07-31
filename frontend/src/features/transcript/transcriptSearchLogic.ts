import type { TranscriptSegment } from "../../types/api";

const VIETNAMESE_LOCALE = "vi-VN";

export interface TranscriptSearchMatch {
  matchIndex: number;
  segmentIndex: number;
  segmentSequenceNumber: number;
  occurrenceIndex: number;
  start: number;
  end: number;
  startTime: number;
}

export function normalizeTranscriptQuery(query: string): string {
  return query.trim().toLocaleLowerCase(VIETNAMESE_LOCALE);
}

export function findTranscriptMatches(
  segments: readonly TranscriptSegment[],
  query: string,
): TranscriptSearchMatch[] {
  const normalizedQuery = normalizeTranscriptQuery(query);
  if (!normalizedQuery) {
    return [];
  }

  const matches: TranscriptSearchMatch[] = [];

  segments.forEach((segment, segmentIndex) => {
    const searchableText = segment.text.toLocaleLowerCase(VIETNAMESE_LOCALE);
    let searchFrom = 0;
    let occurrenceIndex = 0;

    while (searchFrom <= searchableText.length - normalizedQuery.length) {
      const start = searchableText.indexOf(normalizedQuery, searchFrom);
      if (start === -1) {
        break;
      }

      matches.push({
        matchIndex: matches.length,
        segmentIndex,
        segmentSequenceNumber: segment.sequence_number,
        occurrenceIndex,
        start,
        end: start + normalizedQuery.length,
        startTime: segment.start_time,
      });
      occurrenceIndex += 1;
      searchFrom = start + normalizedQuery.length;
    }
  });

  return matches;
}
