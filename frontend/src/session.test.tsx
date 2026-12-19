import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SessionGate, useCanIngest, useIdentity } from "./Session";

function Active() {
  const identity = useIdentity();
  const url = useLocation();
  const canUpload = useCanIngest();
  return (
    <p>
      {identity?.actor} {identity?.role} {canUpload ? "upload" : "inspect"} {url.pathname}
      {url.search}
    </p>
  );
}

function open() {
  render(
    <MemoryRouter initialEntries={["/dashboard"]}>
      <SessionGate>
        <Active />
      </SessionGate>
    </MemoryRouter>,
  );
  return userEvent.setup();
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Workbench access", () => {
  it.each(["analyst", "reviewer"])("opens only the assigned %s case", async (role) => {
    const api = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ user: null, guest_access: true, staff_login: false }))
      .mockResolvedValueOnce(
        Response.json({
          version: "demo:0",
          actor: "Assigned",
          role,
          guest: true,
          evaluation: true,
          expires: Date.now() / 1000 + 7200,
        }),
      )
      .mockResolvedValueOnce(Response.json([{ id: "case" }]));
    vi.stubGlobal("fetch", api);
    const user = open();
    expect(await screen.findByRole("heading", { name: "Review an IPO appraisal." })).toBeInTheDocument();
    expect(screen.getByText(/we use synthetic documents/i)).toBeInTheDocument();
    expect(screen.queryByText(/Example Optics Limited/i)).toBeNull();
    await user.click(await screen.findByRole("button", { name: "Enter as " + role }));
    expect(
      await screen.findByText("Assigned " + role + " inspect /runs/case?tab=review"),
    ).toBeInTheDocument();
    expect(api.mock.calls[1]![0]).toBe("/api/session/guest");
    expect(JSON.parse(api.mock.calls[1]![1].body)).toEqual({ role });
    expect(screen.queryByLabelText("Password")).toBeNull();
  });

  it("only opens staff data after password verification and uses the returned role", async () => {
    const api = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ user: null, guest_access: false, staff_login: true }))
      .mockResolvedValueOnce(Response.json({ detail: "Incorrect account or password." }, { status: 401 }))
      .mockResolvedValueOnce(
        Response.json({
          version: "staff:0",
          actor: "bank.checker",
          role: "reviewer",
          guest: false,
          evaluation: false,
          expires: Date.now() / 1000 + 28800,
        }),
      );
    vi.stubGlobal("fetch", api);
    const user = open();
    await user.type(await screen.findByLabelText("Account"), "Bank.Checker");
    expect(screen.queryByText("Enter as analyst")).toBeNull();
    const password = screen.getByLabelText("Password");
    await user.type(password, "incorrect");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect account or password");
    await user.clear(password);
    await user.type(password, "test password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("bank.checker reviewer inspect /dashboard")).toBeInTheDocument();
    const [url, init] = api.mock.calls[2]!;
    expect(url).toBe("/api/session/login");
    expect(init.headers["X-Auris-Request"]).toBe("1");
    expect(JSON.parse(init.body)).toEqual({ account: "Bank.Checker", password: "test password" });
    expect(JSON.stringify([localStorage, sessionStorage])).not.toContain("test password");
  });
});
