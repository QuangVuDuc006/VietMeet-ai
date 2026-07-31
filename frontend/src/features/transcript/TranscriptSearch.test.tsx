import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { TranscriptSearch } from "./TranscriptSearch";

function renderSearch(
  overrides: Partial<Parameters<typeof TranscriptSearch>[0]> = {},
) {
  const props: Parameters<typeof TranscriptSearch>[0] = {
    query: "kế hoạch",
    resultCount: 3,
    selectedMatchIndex: 0,
    onQueryChange: vi.fn(),
    onNext: vi.fn(),
    onPrevious: vi.fn(),
    onClear: vi.fn(),
    onInteraction: vi.fn(),
    ...overrides,
  };

  render(<TranscriptSearch {...props} />);
  return props;
}

describe("TranscriptSearch", () => {
  it("shows the selected occurrence and total without rendering 0 / 0", () => {
    renderSearch();
    expect(screen.getByText("1 / 3")).toBeVisible();

    renderSearch({
      query: "",
      resultCount: 0,
      selectedMatchIndex: null,
    });
    expect(screen.queryByText("0 / 0")).not.toBeInTheDocument();
  });

  it("supports Enter, Shift+Enter, and Escape", async () => {
    const user = userEvent.setup();
    const props = renderSearch();
    const input = screen.getByRole("searchbox", {
      name: "Tìm trong bản ghi",
    });

    input.focus();
    await user.keyboard("{Enter}");
    expect(props.onNext).toHaveBeenCalledTimes(1);

    await user.keyboard("{Shift>}{Enter}{/Shift}");
    expect(props.onPrevious).toHaveBeenCalledTimes(1);

    await user.keyboard("{Escape}");
    expect(props.onClear).toHaveBeenCalledTimes(1);
  });

  it("restores search input focus after button navigation", async () => {
    const user = userEvent.setup();
    renderSearch();
    const input = screen.getByRole("searchbox", {
      name: "Tìm trong bản ghi",
    });

    await user.click(
      screen.getByRole("button", { name: "Kết quả tiếp theo" }),
    );

    expect(input).toHaveFocus();
  });

  it("disables navigation without matches and exposes no-results feedback", async () => {
    renderSearch({
      query: "ngân sách",
      resultCount: 0,
      selectedMatchIndex: null,
    });

    expect(
      screen.getByRole("button", { name: "Kết quả trước" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Kết quả tiếp theo" }),
    ).toBeDisabled();
    expect(
      screen.getByText("Không tìm thấy kết quả. Thử từ hoặc cụm từ khác."),
    ).toBeVisible();
    await waitFor(() =>
      expect(
        screen.getByText("Không tìm thấy kết quả trong bản ghi."),
      ).toBeInTheDocument(),
    );
  });
});
