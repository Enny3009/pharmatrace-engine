import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Input } from "./form-controls";

describe("Input", () => {
  it("toggles a password field between hidden and visible", async () => {
    render(<Input aria-label="Password" type="password" defaultValue="Secret-2026!" />);
    const input = screen.getByLabelText("Password");
    expect(input).toHaveAttribute("type", "password");

    await userEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(input).toHaveAttribute("type", "text");
    expect(input).toHaveValue("Secret-2026!");

    await userEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(input).toHaveAttribute("type", "password");
  });

  it("adds no toggle to other input types", () => {
    render(<Input aria-label="Email" type="email" />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
