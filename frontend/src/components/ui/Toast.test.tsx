import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Toast } from "./Toast";

describe("Toast", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("keeps the message mounted while the close animation runs", () => {
    vi.useFakeTimers();
    const onDismiss = vi.fn();
    render(<Toast message="Đã lưu thay đổi." onDismiss={onDismiss} />);

    const toast = screen.getByRole("status");
    expect(toast).toHaveAttribute("data-state", "open");

    fireEvent.click(screen.getByRole("button", { name: "Đóng thông báo" }));
    expect(toast).toHaveAttribute("data-state", "closing");
    expect(screen.getByText("Đã lưu thay đổi.")).toBeInTheDocument();

    act(() => vi.advanceTimersByTime(219));
    expect(screen.getByRole("status")).toBeInTheDocument();

    act(() => vi.advanceTimersByTime(1));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("fades out after the automatic display duration", () => {
    vi.useFakeTimers();
    const onDismiss = vi.fn();
    render(<Toast message="Tải lên thành công." onDismiss={onDismiss} />);

    act(() => vi.advanceTimersByTime(2_499));
    expect(screen.getByRole("status")).toHaveAttribute("data-state", "open");

    act(() => vi.advanceTimersByTime(1));
    expect(screen.getByRole("status")).toHaveAttribute("data-state", "closing");

    act(() => vi.advanceTimersByTime(220));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });
});
