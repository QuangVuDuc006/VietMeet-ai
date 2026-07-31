import type { MeetingStatus, MeetingSummary } from "../../types/api";

export type MeetingStatusFilter = "all" | MeetingStatus;
export type MeetingSort =
  | "newest"
  | "oldest"
  | "duration-asc"
  | "duration-desc";

export const MEETING_PAGE_SIZE = 20;

export interface MeetingQuery {
  search: string;
  status: MeetingStatusFilter;
  sort: MeetingSort;
  page: number;
}

export interface MeetingQueryResult {
  meetings: MeetingSummary[];
  total: number;
  page: number;
  pageCount: number;
}

export function readMeetingQuery(search: string): MeetingQuery {
  const params = new URLSearchParams(search);
  const statusValue = params.get("status");
  const allowedStatuses: readonly MeetingStatusFilter[] = [
    "all",
    "pending",
    "processing",
    "completed",
    "failed",
  ];
  const pageValue = Number(params.get("page") ?? "1");
  const sortValue = params.get("sort");
  const allowedSorts: readonly MeetingSort[] = [
    "newest",
    "oldest",
    "duration-asc",
    "duration-desc",
  ];
  return {
    search: params.get("q")?.trim() ?? "",
    status: allowedStatuses.includes(statusValue as MeetingStatusFilter)
      ? (statusValue as MeetingStatusFilter)
      : "all",
    sort: allowedSorts.includes(sortValue as MeetingSort)
      ? (sortValue as MeetingSort)
      : "newest",
    page: Number.isInteger(pageValue) && pageValue > 0 ? pageValue : 1,
  };
}

export function meetingQueryString(query: MeetingQuery): string {
  const params = new URLSearchParams();
  const normalizedSearch = query.search.trim();
  if (normalizedSearch) {
    params.set("q", normalizedSearch);
  }
  if (query.status !== "all") {
    params.set("status", query.status);
  }
  if (query.sort !== "newest") {
    params.set("sort", query.sort);
  }
  if (query.page > 1) {
    params.set("page", String(query.page));
  }
  const value = params.toString();
  return value ? `?${value}` : "";
}

export function queryMeetings(
  meetings: MeetingSummary[],
  query: MeetingQuery,
  pageSize = MEETING_PAGE_SIZE,
): MeetingQueryResult {
  const normalizedSearch = query.search.trim().toLocaleLowerCase("vi-VN");
  const filtered = meetings.filter((meeting) => {
    if (query.status !== "all" && meeting.status !== query.status) {
      return false;
    }
    if (!normalizedSearch) {
      return true;
    }
    return [meeting.title, meeting.original_filename]
      .filter((value): value is string => Boolean(value))
      .some((value) =>
        value.toLocaleLowerCase("vi-VN").includes(normalizedSearch),
      );
  });
  const sorted = [...filtered].sort((left, right) => {
    if (query.sort === "oldest") {
      return Date.parse(left.created_at) - Date.parse(right.created_at);
    }
    if (query.sort === "duration-asc") {
      return (left.duration_seconds ?? Number.POSITIVE_INFINITY) -
        (right.duration_seconds ?? Number.POSITIVE_INFINITY);
    }
    if (query.sort === "duration-desc") {
      return (right.duration_seconds ?? Number.NEGATIVE_INFINITY) -
        (left.duration_seconds ?? Number.NEGATIVE_INFINITY);
    }
    return Date.parse(right.created_at) - Date.parse(left.created_at);
  });
  const pageCount = Math.max(1, Math.ceil(sorted.length / pageSize));
  const page = Math.min(Math.max(1, query.page), pageCount);
  const start = (page - 1) * pageSize;
  return {
    meetings: sorted.slice(start, start + pageSize),
    total: sorted.length,
    page,
    pageCount,
  };
}
