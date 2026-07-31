import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { MeetingFilters } from "./MeetingFilters";

const counts = { all: 8, pending: 1, processing: 2, completed: 4, failed: 1 };

describe("MeetingFilters", () => {
  it("changes status and sort using real accessible controls", async () => {
    const user = userEvent.setup();
    const onStatusChange = vi.fn();
    const onSortChange = vi.fn();
    render(
      <MeetingFilters
        search=""
        status="all"
        sort="newest"
        counts={counts}
        onSearchChange={vi.fn()}
        onStatusChange={onStatusChange}
        onSortChange={onSortChange}
        onClear={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: /Đang xử lý 2/ }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Sắp xếp" }), "duration-desc");
    expect(onStatusChange).toHaveBeenCalledWith("processing");
    expect(onSortChange).toHaveBeenCalledWith("duration-desc");
  });

  it("clears search without moving focus and closes the mobile sheet with Escape", async () => {
    const user = userEvent.setup();
    const onSearchChange = vi.fn();
    render(
      <MeetingFilters
        search="weekly"
        status="failed"
        sort="newest"
        counts={counts}
        onSearchChange={onSearchChange}
        onStatusChange={vi.fn()}
        onSortChange={vi.fn()}
        onClear={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Xóa nội dung tìm kiếm" }));
    expect(onSearchChange).toHaveBeenCalledWith("");
    expect(screen.getByRole("searchbox")).toHaveFocus();

    const mobileFilter = screen.getByRole("button", { name: /Bộ lọc/ });
    await user.click(mobileFilter);
    expect(mobileFilter).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(mobileFilter).toHaveAttribute("aria-expanded", "false");
  });
});
