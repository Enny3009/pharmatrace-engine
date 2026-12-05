import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as React from "react";

import { SelectCheckbox, SelectionBar, useSelection } from "./bulk-delete";

function Harness({ ids, onDelete }: { ids: string[]; onDelete: (picked: string[]) => void }) {
  const sel = useSelection(ids);
  return (
    <>
      <SelectionBar count={sel.selected.length} noun="rows" onClear={sel.clear} onDelete={() => onDelete(sel.selected)} />
      <SelectCheckbox checked={sel.all} indeterminate={sel.some} onChange={sel.toggleAll} label="Select all" />
      {ids.map((id) => (
        <SelectCheckbox key={id} checked={sel.has(id)} onChange={() => sel.toggle(id)} label={`Select ${id}`} />
      ))}
    </>
  );
}

describe("row selection", () => {
  it("selects single rows, all rows, and clears", async () => {
    const onDelete = vi.fn();
    render(<Harness ids={["a", "b", "c"]} onDelete={onDelete} />);
    expect(screen.queryByRole("region", { name: "Selected rows" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByLabelText("Select b"));
    expect(screen.getByText("1 rows selected")).toBeInTheDocument();
    expect((screen.getByLabelText("Select all") as HTMLInputElement).indeterminate).toBe(true);

    await userEvent.click(screen.getByLabelText("Select all"));
    expect(screen.getByText("3 rows selected")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onDelete).toHaveBeenCalledWith(["a", "b", "c"]);

    await userEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.queryByRole("region", { name: "Selected rows" })).not.toBeInTheDocument();
  });

  it("forgets rows that are no longer on screen", async () => {
    const onDelete = vi.fn();
    const { rerender } = render(<Harness ids={["a", "b"]} onDelete={onDelete} />);
    await userEvent.click(screen.getByLabelText("Select a"));
    rerender(<Harness ids={["b", "c"]} onDelete={onDelete} />);
    expect(screen.queryByRole("region", { name: "Selected rows" })).not.toBeInTheDocument();
  });
});
