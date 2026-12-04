import { render, screen } from "@testing-library/react";

import { StatusBadge } from "./badge";

describe("StatusBadge", () => {
  it("renders a readable sentence-case label", () => {
    render(<StatusBadge status="PENDING_APPROVAL" />);
    expect(screen.getByText("Pending approval")).toBeInTheDocument();
  });

  it("colours blocking states as danger and good states as success", () => {
    const { rerender } = render(<StatusBadge status="QUARANTINED" />);
    expect(screen.getByText("Quarantined").className).toMatch(/destructive/);
    rerender(<StatusBadge status="RELEASED" />);
    expect(screen.getByText("Released").className).toMatch(/success/);
  });

  it("renders nothing without a status", () => {
    const { container } = render(<StatusBadge status={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
