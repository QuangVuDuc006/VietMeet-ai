import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AppShell } from "./AppShell";

describe("AppShell", () => {
  it("exposes semantic navigation with real workspace destinations", () => {
    window.history.replaceState(null, "", "/dashboard");
    document.documentElement.dataset.theme = "light";
    render(
      <AppShell>
        <h1>Nội dung</h1>
      </AppShell>,
    );

    expect(
      screen.getByRole("navigation", { name: "Điều hướng chính" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Tổng quan").closest("[aria-current]")).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "Đang xử lý" })).toHaveAttribute(
      "href",
      "/processing",
    );
    expect(screen.getByRole("link", { name: "Lưu trữ" })).toHaveAttribute(
      "href",
      "/archive",
    );
    expect(
      screen.getByRole("button", { name: /Chuyển sang giao diện/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Tạo bản ghi mới" })).toHaveAttribute(
      "href",
      "/recordings/new",
    );
  });

  it("keeps Recordings active on a recording detail URL only", () => {
    window.history.replaceState(null, "", "/recordings/meeting-42");
    render(<AppShell><h1>Chi tiết</h1></AppShell>);

    expect(screen.getByRole("link", { name: "Bản ghi" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Tổng quan" })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: "Đang xử lý" })).not.toHaveAttribute("aria-current");
  });

  it("keeps recording detail focused without rendering workspace navigation", () => {
    window.history.replaceState(null, "", "/recordings/meeting-42");
    render(
      <AppShell variant="detail">
        <h1>Chi tiết</h1>
      </AppShell>,
    );

    expect(
      screen.queryByRole("complementary", { name: "Thanh bên VietMeet AI" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Mở menu" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveTextContent("Chi tiết");
  });
});
