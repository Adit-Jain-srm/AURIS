import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LiveUpdates, UpdateStatus } from "./LiveUpdates";
import { useLoad } from "./hooks";

class FakeSource extends EventTarget {
  static last: FakeSource;
  onmessage: ((event: MessageEvent<string>) => void) | undefined;
  close = vi.fn();
  url: string;
  constructor(url: string) {
    super();
    this.url = url;
    FakeSource.last = this;
  }
  update(version: string) {
    this.onmessage?.(new MessageEvent("message", { data: version }));
  }
}

function Reader({ load }: { load: () => Promise<string> }) {
  const { data } = useLoad(load, []);
  return (
    <div>
      {data}
      <input aria-label="Unrelated draft" defaultValue="local edit" />
    </div>
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("refreshes on a newer revision only, preserves the view and closes a revoked stream", async () => {
  vi.stubGlobal("EventSource", FakeSource);
  const expired = vi.fn();
  window.addEventListener("auris:expired", expired, { once: true });
  const load = vi.fn().mockResolvedValueOnce("Submitted").mockResolvedValue("Approved");
  const view = render(
    <LiveUpdates initial="case:4">
      <Reader load={load} />
      <UpdateStatus />
    </LiveUpdates>,
  );
  expect(await screen.findByText("Submitted")).toBeInTheDocument();
  const draft = screen.getByLabelText("Unrelated draft");
  const source = FakeSource.last;
  expect(source.url).toBe("/api/session/events");
  act(() => source.update("case:4"));
  expect(screen.getByRole("status")).toHaveTextContent("Live updates connected");
  expect(load).toHaveBeenCalledTimes(1);
  act(() => source.update("case:5"));
  await waitFor(() => expect(screen.getByText("Approved")).toBeInTheDocument());
  act(() => {
    source.update("case:5");
    source.update("case:4");
  });
  expect(load).toHaveBeenCalledTimes(2);
  expect(screen.getByLabelText("Unrelated draft")).toBe(draft);
  act(() => source.dispatchEvent(new Event("expired")));
  expect(expired).toHaveBeenCalledTimes(1);
  view.unmount();
  expect(source.close).toHaveBeenCalled();
});

it("checks the session version without EventSource and stops polling on unmount", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("EventSource", undefined);
  const api = vi.fn().mockResolvedValueOnce(Response.json({ version: "case:1" }));
  vi.stubGlobal("fetch", api);
  const load = vi.fn().mockResolvedValueOnce("Pending").mockResolvedValue("Rejected");
  const view = render(
    <LiveUpdates initial="case:0">
      <Reader load={load} />
      <UpdateStatus />
    </LiveUpdates>,
  );
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(api).toHaveBeenCalledWith("/api/session/version", undefined);
  expect(screen.getByText("Rejected")).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("every 5 seconds");
  view.unmount();
  await vi.advanceTimersByTimeAsync(10000);
  expect(api).toHaveBeenCalledTimes(1);
});
