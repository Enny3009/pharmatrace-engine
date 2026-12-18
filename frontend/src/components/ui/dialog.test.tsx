import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as React from "react";

import { Dialog, DialogContent, DialogDescription, DialogTitle } from "./dialog";

function Harness({ onOpenChange, confirmDiscard }: { onOpenChange: (open: boolean) => void; confirmDiscard?: boolean }) {
  const [open, setOpen] = React.useState(true);
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        onOpenChange(o);
      }}
    >
      <DialogContent confirmDiscard={confirmDiscard}>
        <DialogTitle>New product</DialogTitle>
        <DialogDescription>Form</DialogDescription>
        <input aria-label="Name" />
      </DialogContent>
    </Dialog>
  );
}

describe("DialogContent unsaved-changes guard", () => {
  it("closes an untouched dialog straight away", async () => {
    const onOpenChange = vi.fn();
    render(<Harness onOpenChange={onOpenChange} />);
    await userEvent.keyboard("{Escape}");
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("asks before discarding what was typed", async () => {
    const onOpenChange = vi.fn();
    render(<Harness onOpenChange={onOpenChange} />);
    await userEvent.type(screen.getByLabelText("Name"), "Paracetamol");

    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(screen.getByRole("alertdialog", { name: "Discard your changes?" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Keep editing" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("Paracetamol");

    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("starts fresh when reopened after discarding", async () => {
    function Reopen() {
      const [open, setOpen] = React.useState(true);
      return (
        <>
          <button onClick={() => setOpen(true)}>Open</button>
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent>
              <DialogTitle>New product</DialogTitle>
              <DialogDescription>Form</DialogDescription>
              <input aria-label="Name" />
            </DialogContent>
          </Dialog>
        </>
      );
    }
    render(<Reopen />);
    await userEvent.type(screen.getByLabelText("Name"), "Paracetamol");
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
  });

  it("closes a lookup-only dialog without asking, even after typing", async () => {
    const onOpenChange = vi.fn();
    render(<Harness onOpenChange={onOpenChange} confirmDiscard={false} />);
    await userEvent.type(screen.getByLabelText("Name"), "500");
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });
});
