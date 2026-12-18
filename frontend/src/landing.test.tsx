import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import Landing from "./pages/Landing";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function show() {
  return render(
    <MemoryRouter>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/dashboard" element={<h1>Workspace</h1>} />
      </Routes>
    </MemoryRouter>,
  );
}

test("opens immediately with a readable brand, navigation and working sample links", () => {
  const { container } = show();
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("IPO appraisal");
  expect(container.querySelector(".brand-au")).toHaveTextContent("AU");
  expect(container.querySelector(".brand-ris")).toHaveTextContent("ris");
  const nav = screen.getByRole("navigation", { name: "Main" });
  for (const link of nav.querySelectorAll("a")) expect(container.querySelector(link.hash)).toBeTruthy();
  for (const link of screen.getAllByRole("link", { name: /Open workbench/ }))
    expect(link).toHaveAttribute("href", "/dashboard");
  expect([...container.querySelectorAll("a[download]")].map((a) => a.getAttribute("href"))).toEqual([
    "/examples/ipo-working.xlsx",
    "/examples/ic-note.docx",
    "/examples/exceptions-compliance.xlsx",
    "/examples/audit.zip",
  ]);
});

test("keeps the decorative background out of the reading controls", () => {
  const { container } = show();
  expect(container.querySelector(".engraving")).toHaveAttribute("aria-hidden", "true");
  expect(screen.queryByRole("button", { name: /background motion/i })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Next reading" }));
  expect(screen.getByRole("slider")).toHaveAttribute("aria-valuetext", "Minimum bid 140 shares");
});

test("selecting a printed row moves the lens, result and source to the same reading", () => {
  const { container } = show();
  const lens = screen.getByRole("slider");
  const result = container.querySelector(".slip-result");
  const row = screen.getByRole("button", { name: "Inspect Minimum bid" });
  fireEvent.focus(row);
  expect(container.querySelector(".instrument")).toHaveAttribute("data-inspecting");
  fireEvent.click(row);
  expect(row).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: "Inspect Price band" })).toHaveAttribute("aria-pressed", "false");
  expect(lens).toHaveAttribute("aria-valuetext", "Minimum bid 140 shares");
  expect(result).toHaveTextContent("140 shares");
  expect(screen.getByRole("dialog", { hidden: true })).toHaveTextContent("MINIMUM OF 140 EQUITY SHARES");

  fireEvent.keyDown(lens, { key: "ArrowDown" });
  expect(screen.getByRole("button", { name: "Inspect P/E at cap" })).toHaveAttribute("aria-pressed", "true");
  expect(result).toHaveTextContent("21.00×");
  fireEvent.click(screen.getByRole("button", { name: "Next reading" }));
  expect(screen.getByRole("button", { name: "Inspect Price band" })).toHaveAttribute("aria-pressed", "true");
});

test("the lens, keyboard and citation track the same readings with bounded arrow navigation", () => {
  show();
  const lens = screen.getByRole("slider");
  expect(lens).toHaveAttribute("aria-valuetext", "Price band ₹100 – ₹105");
  fireEvent.click(screen.getByRole("button", { name: "Next reading" }));
  expect(lens).toHaveAttribute("aria-valuetext", "Minimum bid 140 shares");
  fireEvent.keyDown(lens, { key: "End" });
  fireEvent.keyDown(lens, { key: "ArrowDown" });
  expect(lens).toHaveAttribute("aria-valuenow", "3");
  // jsdom has the element but lacks the browser's dialog methods.
  const modal = screen.getByRole("dialog", { hidden: true }) as HTMLDialogElement;
  modal.showModal = () => {
    modal.open = true;
  };
  modal.close = () => {
    modal.open = false;
  };
  fireEvent.click(screen.getByRole("button", { name: "View source · p. 1" }));
  const source = screen.getByRole("dialog");
  expect(source).toHaveTextContent("21.00 TIMES");
  expect(screen.getByRole("link", { name: /Open original PDF/ })).toHaveAttribute(
    "href",
    "/examples/price-band.pdf",
  );
  fireEvent.click(screen.getByRole("button", { name: "Close source" }));
  expect(source).not.toHaveAttribute("open");
});

test("switching price scenarios reconciles both market caps", () => {
  show();
  expect(screen.getByText("₹52.50 crore")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /₹100 floor/ }));
  expect(screen.getByText("₹50.00 crore")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /₹105 cap/ })).toHaveAttribute("aria-pressed", "false");
});

test("commits on click, then enters the workspace after the page turn", () => {
  vi.useFakeTimers();
  show();
  fireEvent.click(screen.getAllByRole("link", { name: /Open workbench/ })[0]!);
  expect(screen.getByText("Opening…")).toBeInTheDocument();
  act(() => vi.advanceTimersByTime(500));
  expect(screen.getByText("Workspace")).toBeInTheDocument();
});

test("the compact menu closes on Escape and returns focus to its toggle", () => {
  show();
  const toggle = screen.getByRole("button", { name: "Open menu" });
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  fireEvent.keyDown(screen.getByRole("link", { name: "How it works" }), { key: "Escape" });
  expect(toggle).toHaveFocus();
  expect(toggle).toHaveAttribute("aria-expanded", "false");
});

test("reduced motion navigates immediately", () => {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: q.includes("reduce"),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  show();
  fireEvent.click(screen.getAllByRole("link", { name: /Open workbench/ })[0]!);
  expect(screen.getByText("Workspace")).toBeInTheDocument();
});
