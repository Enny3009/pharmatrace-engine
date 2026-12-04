import { render, screen } from "@testing-library/react";

import { StatusBadge } from "./badge";

describe("StatusBadge", () => {
  it("renders a readable label", () => {
    render(<StatusBadge status="PENDING_APPROVAL" />);
    expect(screen.getByText("pending approval")).toBeInTheDocument();
  });

  it("colours blocking states as danger and good states as success", () => {
    const { rerender } = render(<StatusBadge status="QUARANTINED" />);
    expect(screen.getByText("quarantined").className).toMatch(/destructive/);
    rerender(<StatusBadge status="RELEASED" />);
    expect(screen.getByText("released").className).toMatch(/success/);
  });

  it("renders nothing without a status", () => {
    const { container } = render(<StatusBadge status={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
