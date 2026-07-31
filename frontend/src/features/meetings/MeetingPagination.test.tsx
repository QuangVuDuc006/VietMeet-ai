import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { MeetingPagination } from "./MeetingPagination";

describe("MeetingPagination", () => {
  it("shows an item range and navigates without losing query-owned state", async () => {
    const user = userEvent.setup();
    const onPageChange = vi.fn();
    render(<MeetingPagination page={2} pageCount={3} pageSize={20} total={44} onPageChange={onPageChange} />);

    expect(screen.getByText("21–40")).toBeVisible();
    expect(screen.getByText(/trong 44 cuộc họp/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Trang 2" })).toHaveAttribute("aria-current", "page");
    await user.click(screen.getByRole("button", { name: "Trang tiếp theo" }));
    expect(onPageChange).toHaveBeenCalledWith(3);
  });
});
