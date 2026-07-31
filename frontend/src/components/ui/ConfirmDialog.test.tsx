import { useState } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ConfirmDialog } from "./ConfirmDialog";

function DialogHarness({ isPending = false }: { isPending?: boolean }) {
  const [isOpen, setIsOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setIsOpen(true)}>
        Mở hộp thoại
      </button>
      <ConfirmDialog
        isOpen={isOpen}
        title="Xóa cuộc họp này?"
        description={<p>Dữ liệu sẽ không thể khôi phục.</p>}
        confirmLabel="Xóa cuộc họp"
        isPending={isPending}
        onCancel={() => setIsOpen(false)}
        onConfirm={vi.fn()}
      />
    </>
  );
}

describe("ConfirmDialog", () => {
  it("traps focus, closes with Escape, and restores trigger focus", async () => {
    const user = userEvent.setup();
    render(<DialogHarness />);
    const trigger = screen.getByRole("button", { name: "Mở hộp thoại" });

    await user.click(trigger);
    const dialog = screen.getByRole("dialog", {
      name: "Xóa cuộc họp này?",
    });
    const cancel = within(dialog).getByRole("button", { name: "Hủy" });
    const confirm = within(dialog).getByRole("button", {
      name: "Xóa cuộc họp",
    });
    await waitFor(() => expect(cancel).toHaveFocus());

    await user.keyboard("{Shift>}{Tab}{/Shift}");
    expect(confirm).toHaveFocus();
    await user.keyboard("{Tab}");
    expect(cancel).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("cannot be dismissed while its destructive request is pending", async () => {
    const user = userEvent.setup();
    render(<DialogHarness isPending />);

    await user.click(screen.getByRole("button", { name: "Mở hộp thoại" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog).toHaveAttribute("aria-busy", "true");
    expect(within(dialog).getAllByText("Đang xử lý…")).toHaveLength(2);

    await user.keyboard("{Escape}");
    expect(dialog).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Hủy" })).toBeDisabled();
    expect(
      within(dialog).getByRole("button", { name: "Đang xử lý…" }),
    ).toBeDisabled();
  });
});
