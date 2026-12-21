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
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
    "IPO appraisal",
  );
  expect(container.querySelector(".brand-au")).toHaveTextContent("AU");
  expect(container.querySelector(".brand-ris")).toHaveTextContent("ris");
  const nav = screen.getByRole("navigation", { name: "Main" });
  expect(screen.getByRole("link", { name: "Watch pitch" })).toHaveAttribute("href", "/pitch");
  for (const link of nav.querySelectorAll("a"))
    expect(container.querySelector(link.hash)).toBeTruthy();
  for (const link of screen.getAllByRole("link", { name: /Open workbench/ }))
    expect(link).toHaveAttribute("href", "/dashboard");
  expect(
    [...container.querySelectorAll("a[download]")].map((a) =>
      a.getAttribute("href"),
    ),
  ).toEqual([
    "/examples/ipo-working.xlsx",
    "/examples/ic-note.docx",
    "/examples/exceptions-compliance.xlsx",
    "/examples/audit.zip",
  ]);
});

// The board reads the page on a timer; with reduced motion it opens already filled in.
function filledBoard() {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: q.includes("reduce"),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  return show();
}

test.each(["default", "reduced"])("the hero keeps both decorative layers with %s motion", (motion) => {
  const { container } = motion === "reduced" ? filledBoard() : show();
  const engraving = container.querySelector(".hero-stage .engraving");
  expect(engraving).toHaveAttribute("aria-hidden", "true");
  expect(engraving?.querySelector("svg.contours:not(.counterprint) path")).toBeInTheDocument();
  expect(engraving?.querySelector("svg.counterprint path")).toBeInTheDocument();
});

test("switching to reduced motion stops the example on the chosen figure without a reload", () => {
  vi.useFakeTimers();
  const preference = Object.assign(new EventTarget(), { matches: false });
  vi.stubGlobal("matchMedia", () => preference);
  const { container } = show();
  const bid = screen.getByRole("button", { name: "Minimum bid 140 shares" });
  fireEvent.click(bid);
  expect(container.querySelector(".cell")).not.toHaveClass("landed");

  function reduce(matches: boolean) {
    preference.matches = matches;
    act(() => {
      preference.dispatchEvent(new Event("change"));
    });
  }
  reduce(true);
  expect(container.querySelector(".cell")).toHaveClass("landed");
  expect(container.querySelector(".cell-body strong")).toHaveTextContent("140 shares");
  act(() => vi.advanceTimersByTime(12_000));
  expect(bid).toHaveAttribute("aria-pressed", "true");
  expect(container.querySelector(".chip, .spark, .steps .run")).toBeNull();
  reduce(false);
  expect(bid).toHaveAttribute("aria-pressed", "true");
  expect(container.querySelector(".cell")).not.toHaveClass("landed");
});

test("the hero tells one figure after another, like a story", () => {
  vi.useFakeTimers();
  const { container } = show();
  const steps = screen.getByRole("group", { name: "Choose a figure" });
  const pressed = () =>
    [...steps.querySelectorAll("button")].findIndex(
      (b) => b.getAttribute("aria-pressed") === "true",
    );
  // Step the clock so each render can schedule its own next timer.
  const wait = (ms: number) => {
    for (let t = 0; t < ms; t += 100) act(() => vi.advanceTimersByTime(100));
  };
  wait(600);
  expect(pressed()).toBe(0);
  // The figure lifts, flies into the cell, is read, then the next one starts.
  wait(1500);
  expect(container.querySelector(".cell")).toHaveClass("landed");
  expect(pressed()).toBe(0);
  wait(4500);
  expect(pressed()).toBe(1);
});

test("the page and the cell are pictures; the figure buttons are the controls", () => {
  const { container } = filledBoard();
  for (const part of [".lens", ".wires", ".cell-body"])
    expect(container.querySelector(part)).toHaveAttribute(
      "aria-hidden",
      "true",
    );
  expect(container.querySelector(".trace-reading")).toHaveTextContent(
    "Price band ₹100 – ₹105",
  );
  expect(
    screen.getByRole("button", { name: "Price band ₹100 – ₹105" }),
  ).toHaveAttribute("aria-pressed", "true");
  expect(
    screen
      .getAllByRole("button", { name: /.+/ })
      .filter((b) => b.closest(".steps")),
  ).toHaveLength(7);
});

test("picking a figure lights the words it was read from", () => {
  const { container } = filledBoard();
  const row = screen.getByRole("button", { name: "Minimum bid 140 shares" });
  fireEvent.click(row);
  expect(row).toHaveAttribute("aria-pressed", "true");
  expect(
    screen.getByRole("button", { name: "Price band ₹100 – ₹105" }),
  ).toHaveAttribute("aria-pressed", "false");
  expect(container.querySelector(".cell strong")).toHaveTextContent(
    "140 shares",
  );
  const reading = container.querySelector(".trace-reading")!;
  expect(reading).toHaveTextContent("Minimum bid 140 shares");
  expect(reading).toHaveTextContent("Page 1, line 9");
  expect(
    [...container.querySelectorAll(".src.lit")].map((e) => e.textContent),
  ).toEqual(["140 EQUITY SHARES"]);
});

test("a calculated value traces back to both of its inputs", () => {
  const { container } = filledBoard();
  fireEvent.click(
    screen.getByRole("button", { name: "Discount to peers 30.0%" }),
  );
  expect(
    [...container.querySelectorAll(".src.lit")].map((e) => e.textContent),
  ).toEqual(["21.00", "30.00 TIMES"]);
  expect(container.querySelector(".trace-reading")).toHaveTextContent(
    "Calculated: 1 − 21.00 ÷ 30.00",
  );
});

test("the citation opens the source of the chosen value and closes again", () => {
  filledBoard();
  fireEvent.click(screen.getByRole("button", { name: "P/E at cap 21.00×" }));
  // jsdom has the element but lacks the browser's dialog methods.
  const modal = screen.getByRole("dialog", {
    hidden: true,
  }) as HTMLDialogElement;
  modal.showModal = () => {
    modal.open = true;
  };
  modal.close = () => {
    modal.open = false;
  };
  fireEvent.click(screen.getByRole("button", { name: /View source/ }));
  const source = screen.getByRole("dialog");
  expect(source).toHaveTextContent("Page 1, line 10");
  expect(source).toHaveTextContent("21.00 TIMES");
  expect(
    screen.getByRole("link", { name: /Open original PDF/ }),
  ).toHaveAttribute("href", "/examples/price-band.pdf");
  fireEvent.click(screen.getByRole("button", { name: "Close source" }));
  expect(modal).not.toHaveAttribute("open");
});

test("switching price scenarios reconciles both market caps", () => {
  show();
  expect(screen.getByText("₹52.50 crore")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /₹100 floor/ }));
  expect(screen.getByText("₹50.00 crore")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /₹105 cap/ })).toHaveAttribute(
    "aria-pressed",
    "false",
  );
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
  fireEvent.keyDown(screen.getByRole("link", { name: "How it works" }), {
    key: "Escape",
  });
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

test("shows the measured figures under the hero, with their basis", () => {
  const { container } = show();
  const figures = container.querySelector(".hero-copy dl");
  expect(figures).toHaveAccessibleName("Measured on the hackathon packet");
  for (const text of ["604", "2.7 min", "54/54", "2-person"]) expect(figures).toHaveTextContent(text);
  expect(figures).toHaveAttribute("title", expect.stringContaining("Review time is extra"));
});

test("the workbench preview shows the source of the exception you pick", () => {
  show();
  const preview = screen.getByRole("region", { name: /One screen for the/ });
  expect(preview).toHaveTextContent("anchor_allocation.pdf");
  expect(preview).toHaveTextContent("Entered: ₹150");
  const rating = screen.getByRole("button", { name: /Credit rating rule R01/ });
  fireEvent.click(rating);
  expect(rating).toHaveAttribute("aria-pressed", "true");
  expect(preview).toHaveTextContent("Crisil BBB/Stable");
  expect(
    screen.getByRole("link", { name: /Try the analyst exercise/ }),
  ).toHaveAttribute("href", "/dashboard");
});
