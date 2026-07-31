import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Button } from "./Button";
import { ErrorState } from "./ErrorState";
import { IconButton } from "./IconButton";
import { Progress } from "./Progress";
import { StatusBadge, type StatusBadgeStatus } from "./StatusBadge";

describe("Button", () => {
  it.each(["primary", "secondary", "ghost", "danger"] as const)(
    "renders the %s variant",
    (variant) => {
      render(<Button variant={variant}>Thao tác</Button>);

      expect(screen.getByRole("button", { name: "Thao tác" })).toHaveClass(
        `ui-button--${variant}`,
      );
    },
  );

  it("disables interaction and exposes its loading state", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(
      <Button isLoading loadingLabel="Đang lưu" onClick={onClick}>
        Lưu
      </Button>,
    );

    const button = screen.getByRole("button", { name: "Đang lưu" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    await user.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });
});

describe("IconButton", () => {
  it("uses its required label as the accessible name", () => {
    render(
      <IconButton label="Đóng">
        <svg aria-hidden="true" />
      </IconButton>,
    );

    expect(screen.getByRole("button", { name: "Đóng" })).toBeInTheDocument();
  });
});

describe("StatusBadge", () => {
  const statuses: Array<[StatusBadgeStatus, string]> = [
    ["pending", "Đang chờ"],
    ["processing", "Đang xử lý"],
    ["completed", "Hoàn tất"],
    ["failed", "Thất bại"],
  ];

  it.each(statuses)("renders text for the %s status", (status, label) => {
    render(<StatusBadge status={status} />);

    expect(screen.getByText(label)).toBeVisible();
  });
});

describe("Progress", () => {
  it("exposes a clamped value through ARIA", () => {
    render(<Progress value={132} label="Đang tạo bản ghi" />);

    const progress = screen.getByRole("progressbar", {
      name: "Đang tạo bản ghi",
    });
    expect(progress).toHaveAttribute("aria-valuemin", "0");
    expect(progress).toHaveAttribute("aria-valuemax", "100");
    expect(progress).toHaveAttribute("aria-valuenow", "100");
  });
});

describe("ErrorState", () => {
  it("runs the optional retry action", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(
      <ErrorState
        message="Không thể kết nối đến máy chủ."
        onRetry={onRetry}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Thử lại" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

