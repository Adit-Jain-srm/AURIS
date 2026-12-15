import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import Landing, { LOAD_MS } from "./pages/Landing";

beforeEach(() => {
  window.sessionStorage.clear();
  vi.useFakeTimers();
  // jsdom has no canvas: the ring simply draws nothing
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function renderLanding() {
  return render(
    <MemoryRouter>
      <Landing />
    </MemoryRouter>,
  );
}

test("the intro fills a sunburst, wipes across, then reveals the page", () => {
  const { container } = renderLanding();
  const root = container.querySelector(".mx");
  expect(container.querySelectorAll(".mx-sun line")).toHaveLength(44);
  expect(root).not.toHaveClass("mx-on");
  act(() => {
    vi.advanceTimersByTime(LOAD_MS);
  });
  expect(container.querySelector(".mx-intro")).toHaveClass("is-wiping");
  act(() => {
    vi.advanceTimersByTime(900);
  });
  expect(root).toHaveClass("mx-on");
  act(() => {
    vi.advanceTimersByTime(1000);
  });
  expect(container.querySelector(".mx-intro")).toBeNull();
  expect(window.sessionStorage.getItem("auris-intro-seen")).toBe("1");
});

test("the intro plays once a session and can be skipped with a click", () => {
  const first = renderLanding();
  fireEvent.click(first.container.querySelector(".mx-intro")!);
  expect(first.container.querySelector(".mx-intro")).toBeNull();
  first.unmount();
  const again = renderLanding();
  expect(again.container.querySelector(".mx-intro")).toBeNull();
  expect(again.container.querySelector(".mx")).toHaveClass("mx-on");
});

test("Meet Auris, the nav and the way into the workbench", () => {
  renderLanding();
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Meet Auris");
  const nav = screen.getByRole("navigation", { name: "Main" });
  expect([...nav.querySelectorAll("a")].map((a) => a.textContent)).toEqual([
    "Abilities",
    "How it works",
    "Audit trail",
  ]);
  for (const link of screen.getAllByRole("link", { name: /Open the workbench/ })) {
    expect(link).toHaveAttribute("href", "/dashboard");
  }
  expect(screen.getByRole("link", { name: /Way to Workbench/ })).toHaveAttribute("href", "/dashboard");
  expect(screen.getByText("every number traceable.")).toBeInTheDocument();
  for (const step of ["AI reads", "Code calculates", "People approve"]) {
    expect(screen.getByRole("heading", { name: step })).toBeInTheDocument();
  }
});

test("AURIS is always AU in orange and RIS in black", () => {
  const { container } = renderLanding();
  const marks = [...container.querySelectorAll(".brand-word")];
  expect(marks.length).toBeGreaterThanOrEqual(4); // logo, headline, paragraph, footer
  for (const mark of marks) {
    expect(mark.querySelector(".brand-au")?.textContent?.toUpperCase()).toBe("AU");
    expect(mark.querySelector(".brand-ris")?.textContent?.toUpperCase()).toBe("RIS");
  }
  // no bare "AURIS" left in visible text outside the brand mark
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    expect(node.textContent ?? "").not.toMatch(/auris/i);
  }
});
