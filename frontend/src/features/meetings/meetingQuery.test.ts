import { describe, expect, it } from "vitest";

import type { MeetingSummary } from "../../types/api";
import {
  meetingQueryString,
  queryMeetings,
  readMeetingQuery,
} from "./meetingQuery";

function meeting(id: string, status: MeetingSummary["status"], title: string): MeetingSummary {
  return {
    id,
    title,
    original_filename: `${id}.wav`,
    duration_seconds: 60,
    status,
    current_stage: null,
    progress: status === "completed" ? 100 : 25,
    error_code: null,
    error_message: null,
    segment_count: status === "completed" ? 2 : 0,
    created_at: "2026-07-30T10:00:00Z",
    updated_at: "2026-07-30T10:00:00Z",
    completed_at: status === "completed" ? "2026-07-30T10:01:00Z" : null,
    processing_duration_seconds: null,
  };
}

const meetings = [
  meeting("strategy", "completed", "Họp chiến lược Q4"),
  meeting("interview", "processing", "Phỏng vấn ứng viên"),
  meeting("workshop", "failed", "Workshop sản phẩm"),
];

describe("meeting query adapter", () => {
  it("searches title and filename without coupling filtering to components", () => {
    expect(queryMeetings(meetings, { search: "CHIẾN LƯỢC", status: "all", sort: "newest", page: 1 }).meetings.map((item) => item.id)).toEqual(["strategy"]);
    expect(queryMeetings(meetings, { search: "interview.wav", status: "all", sort: "newest", page: 1 }).meetings.map((item) => item.id)).toEqual(["interview"]);
  });

  it("filters status and clamps pagination to an available page", () => {
    const result = queryMeetings(meetings, { search: "", status: "completed", sort: "newest", page: 9 }, 1);
    expect(result).toMatchObject({ total: 1, page: 1, pageCount: 1 });
    expect(result.meetings[0].id).toBe("strategy");
  });

  it("round-trips dashboard state through the URL", () => {
    const search = meetingQueryString({ search: "họp quý", status: "processing", sort: "duration-desc", page: 3 });
    expect(search).toBe("?q=h%E1%BB%8Dp+qu%C3%BD&status=processing&sort=duration-desc&page=3");
    expect(readMeetingQuery(search)).toEqual({ search: "họp quý", status: "processing", sort: "duration-desc", page: 3 });
  });

  it("sorts by duration without mutating the API list", () => {
    const source = [
      { ...meetings[0], duration_seconds: 120 },
      { ...meetings[1], duration_seconds: 30 },
      { ...meetings[2], duration_seconds: 90 },
    ];
    const result = queryMeetings(source, { search: "", status: "all", sort: "duration-asc", page: 1 });
    expect(result.meetings.map((item) => item.id)).toEqual(["interview", "workshop", "strategy"]);
    expect(source.map((item) => item.id)).toEqual(["strategy", "interview", "workshop"]);
  });
});
