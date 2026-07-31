import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { navigate } from "../app/navigation";
import { useMeetings } from "../hooks/useMeetings";
import { useServiceHealth } from "../hooks/useServiceHealth";
import type { MeetingSummary } from "../types/api";
import { WorkspaceRouter } from "./WorkspaceRouter";

vi.mock("../hooks/useMeetings", () => ({ useMeetings: vi.fn() }));
vi.mock("../hooks/useServiceHealth", () => ({ useServiceHealth: vi.fn() }));

const mockUseMeetings = vi.mocked(useMeetings);
const mockUseServiceHealth = vi.mocked(useServiceHealth);

function meeting(
  id: string,
  status: MeetingSummary["status"] = "completed",
  archivedAt: string | null = null,
): MeetingSummary {
  return {
    id,
    title: `Bản ghi ${id}`,
    original_filename: `${id}.mp3`,
    duration_seconds: 60,
    status,
    current_stage:
      status === "processing"
        ? "speech_to_text"
        : status === "pending"
          ? "queued"
          : null,
    progress:
      status === "processing"
        ? 50
        : status === "pending"
          ? 0
          : status === "completed"
            ? 100
            : 40,
    error_code: status === "failed" ? "processing_failed" : null,
    error_message: status === "failed" ? "Không thể xử lý audio." : null,
    segment_count: status === "completed" ? 2 : 0,
    created_at: `2026-07-${String(10 + Number(id.replace(/\D/g, "") || 0)).padStart(2, "0")}T10:00:00Z`,
    updated_at: "2026-07-30T10:05:00Z",
    completed_at: status === "completed" ? "2026-07-30T10:05:00Z" : null,
    processing_duration_seconds: null,
    archived_at: archivedAt,
  };
}

const meetings = [
  meeting("1"),
  meeting("2"),
  meeting("3"),
  meeting("4"),
  meeting("5"),
  meeting("6"),
  meeting("pending", "pending"),
  meeting("processing", "processing"),
  meeting("failed", "failed"),
  meeting("archived", "completed", "2026-07-31T10:00:00Z"),
];

beforeEach(() => {
  window.history.replaceState(null, "", "/dashboard");
  window.localStorage.clear();
  document.documentElement.dataset.theme = "light";
  mockUseMeetings.mockReturnValue({
    meetings,
    isLoading: false,
    error: null,
    refetch: vi.fn(async () => undefined),
    removeMeeting: vi.fn(),
    markMeetingRetryAccepted: vi.fn(),
    markMeetingArchived: vi.fn(),
    markMeetingRestored: vi.fn(),
  });
  mockUseServiceHealth.mockReturnValue({
    status: "online",
    check: vi.fn(async () => undefined),
  });
});

describe("Workspace route architecture", () => {
  it("renders the new sidebar and marks only the current URL destination active", () => {
    render(<WorkspaceRouter />);
    const navigation = screen.getByRole("navigation", {
      name: "Điều hướng chính",
    });
    expect(
      within(navigation).getByRole("link", { name: "Tổng quan" }),
    ).toHaveAttribute("aria-current", "page");
    expect(
      within(navigation).getByRole("link", { name: "Bản ghi" }),
    ).not.toHaveAttribute("aria-current");
    expect(
      within(navigation).getByRole("link", { name: "Đang xử lý 2 mục" }),
    ).toHaveAttribute("href", "/processing");
    expect(
      within(navigation).getByRole("link", { name: "Lưu trữ 1 mục" }),
    ).toHaveAttribute("href", "/archive");
    expect(
      within(navigation).getByRole("link", { name: "Cài đặt" }),
    ).toHaveAttribute("href", "/settings");
  });

  it("uses the primary create action for real client-side navigation", async () => {
    const user = userEvent.setup();
    render(<WorkspaceRouter />);
    await user.click(screen.getByRole("link", { name: "Tạo bản ghi mới" }));
    expect(window.location.pathname).toBe("/recordings/new");
    expect(
      screen.getByRole("heading", { name: "Tạo bản ghi mới", level: 1 }),
    ).toBeVisible();
  });

  it("limits Dashboard recent recordings to five and links to the full library", () => {
    render(<WorkspaceRouter />);
    const recent = screen
      .getByRole("heading", { name: "Bản ghi gần đây" })
      .closest("section");
    expect(recent).not.toBeNull();
    expect(within(recent as HTMLElement).getAllByRole("listitem")).toHaveLength(
      5,
    );
    expect(
      within(recent as HTMLElement).getByRole("button", {
        name: "Xem tất cả bản ghi",
      }),
    ).toBeVisible();
  });

  it("renders the full active list on Recordings", async () => {
    render(<WorkspaceRouter />);
    navigate("/recordings");
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Bản ghi", level: 1 }),
      ).toBeVisible(),
    );
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(10);
    expect(screen.queryByText("Bản ghi archived")).not.toBeInTheDocument();
  });

  it("filters the Processing screen by real failed status", async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/processing");
    render(<WorkspaceRouter />);
    await user.click(screen.getByRole("button", { name: "Thất bại 1" }));
    expect(screen.getByText("Bản ghi failed")).toBeVisible();
    expect(screen.queryByText("Bản ghi processing")).not.toBeInTheDocument();
    expect(screen.queryByText("Bản ghi pending")).not.toBeInTheDocument();
  });

  it("opens the mobile drawer and closes it after choosing a route", async () => {
    const user = userEvent.setup();
    render(<WorkspaceRouter />);
    const sidebar = screen.getByRole("complementary", {
      name: "Thanh bên VietMeet AI",
    });
    await user.click(screen.getByRole("button", { name: "Mở menu" }));
    expect(sidebar).toHaveClass("product-sidebar--open");
    await user.click(screen.getByRole("link", { name: "Cài đặt" }));
    expect(sidebar).not.toHaveClass("product-sidebar--open");
    expect(
      screen.getByRole("heading", { name: "Cài đặt", level: 1 }),
    ).toBeVisible();
  });

  it("preserves browser back and forward navigation between top-level routes", async () => {
    const user = userEvent.setup();
    render(<WorkspaceRouter />);
    await user.click(screen.getByRole("link", { name: "Bản ghi" }));
    expect(
      screen.getByRole("heading", { name: "Bản ghi", level: 1 }),
    ).toBeVisible();

    window.history.back();
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Tổng quan", level: 1 }),
      ).toBeVisible(),
    );

    window.history.forward();
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Bản ghi", level: 1 }),
      ).toBeVisible(),
    );
  });

  it("redirects unknown and legacy URLs without leaving a broken screen", async () => {
    window.history.replaceState(null, "", "/not-a-route");
    const { unmount } = render(<WorkspaceRouter />);
    await waitFor(() => expect(window.location.pathname).toBe("/dashboard"));
    expect(
      screen.getByRole("heading", { name: "Tổng quan", level: 1 }),
    ).toBeVisible();
    unmount();

    window.history.replaceState(null, "", "/meetings");
    render(<WorkspaceRouter />);
    await waitFor(() => expect(window.location.pathname).toBe("/recordings"));
    expect(
      screen.getByRole("heading", { name: "Bản ghi", level: 1 }),
    ).toBeVisible();
  });
});
