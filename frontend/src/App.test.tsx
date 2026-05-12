import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import App from "./App";

vi.mock("./components/GraphPanel", () => ({
  GraphPanel: () => <div data-testid="graph-panel" />,
}));

test("renders the step flow", () => {
  vi.stubGlobal("fetch", vi.fn());

  render(<App />);

  expect(screen.getAllByText("Synthetic Data").length).toBeGreaterThan(0);
  expect(screen.getByRole("button", { name: /analysis/i })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /graph/i })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /generate/i })).toBeInTheDocument();
});
