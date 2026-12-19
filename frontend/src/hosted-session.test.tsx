import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";

async function openHosted(search: string, fetch: ReturnType<typeof vi.fn>) {
  // The API client reads the build mode and URL once, at page load.
  vi.resetModules();
  vi.stubEnv("MODE", "demo");
  vi.stubGlobal("fetch", fetch);
  window.history.replaceState(null, "", "/dashboard" + search);
  const { SessionGate, SessionMenu } = await import("./Session");
  render(
    <MemoryRouter initialEntries={["/dashboard" + search]}>
      <SessionGate>
        <SessionMenu />
      </SessionGate>
    </MemoryRouter>,
  );
}

afterEach(() => {
  window.history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

const guestAccess = { user: null, guest_access: true, staff_login: false };

it("recovers the interactive roles on old automatic snapshot links", async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json(guestAccess));
  await openHosted("?snapshot=auto", fetch);
  expect(await screen.findByRole("button", { name: "Enter as reviewer" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Enter as analyst" })).toBeVisible();
  expect(fetch).toHaveBeenCalledWith("/api/session", undefined);
});

it("keeps an explicit sample independent of session storage", async () => {
  const fetch = vi.fn();
  await openHosted("?snapshot=1", fetch);
  expect(screen.getByRole("link", { name: "Choose a role" })).toHaveAttribute("href", "/dashboard");
  expect(fetch).not.toHaveBeenCalled();
});

it("offers retry and a separate sample when storage is missing", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ detail: "Evaluation storage is not configured." }, { status: 503 }))
    .mockResolvedValueOnce(Response.json(guestAccess));
  const user = userEvent.setup();
  await openHosted("", fetch);
  expect(await screen.findByRole("link", { name: /read-only sample/ })).toHaveAttribute(
    "href",
    "/dashboard?snapshot=1",
  );
  await user.click(screen.getByRole("button", { name: "Retry connection" }));
  expect(await screen.findByRole("button", { name: "Enter as analyst" })).toBeVisible();
});
