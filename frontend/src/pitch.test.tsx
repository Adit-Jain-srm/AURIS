import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import App from "./App";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function open(path = "/pitch") {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("scrollTo", vi.fn());
  const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
  const video = screen.getByLabelText(/walkthrough with English captions/) as HTMLVideoElement;
  return { fetch, play, video, user: userEvent.setup() };
}

it.each(["/pitch/", "/pitch.html"])("keeps %s outside the workbench session", (path) => {
  const { fetch, video } = open(path);
  expect(video).toBeVisible();
  expect(document.title).toMatch(/pitch/i);
  expect(fetch).not.toHaveBeenCalled();
});

it("opens the pitch without a session or autoplay and links the project materials", () => {
  const { fetch, play, video } = open();
  expect(fetch).not.toHaveBeenCalled();
  expect(play).not.toHaveBeenCalled();
  expect(video.preload).toBe("none");
  expect(video).toHaveAttribute("playsinline");
  expect(document.title).toMatch(/pitch/i);
  const repo = "https://github.com/Adit-Jain-srm/AURIS";
  for (const [name, href] of [
    [/GitHub repository/, repo],
    [/Pitch deck.*PowerPoint/, repo + "/blob/main/Docs/AURIS-pitch-deck.pptx"],
    [/Documentation/, repo + "/tree/main/Docs"],
    [/Sample reports/, "/#outputs"],
    [/Evaluation scorecard/, repo + "/blob/main/Docs/evaluation-scorecard.md"],
    [/Demo guide/, repo + "/blob/main/Docs/demo-questions.md"],
    [/Transcript/, "/media/auris-transcript.txt"],
    [/Download/, video.getAttribute("src")],
    [/Open workbench/, "/dashboard"],
  ] as const) {
    expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
  }
});

it("seeks directly to sign-off and follows native playback and scrubbing", async () => {
  const { user, video, play } = open();
  await user.click(screen.getByRole("button", { name: /Reviewer sign-off/ }));
  expect(video.currentTime).toBeCloseTo(5800 / 30);
  expect(video.controls).toBe(true);
  expect(play).toHaveBeenCalledOnce();
  video.currentTime = 235;
  fireEvent.timeUpdate(video);
  expect(screen.getByRole("button", { current: "time" })).toHaveTextContent("Reports and audit");
  await user.click(screen.getByRole("button", { name: /price discrepancy/ }));
  expect(video.currentTime).toBe(0);
});

it("retains the transcript and direct video link if playback fails", async () => {
  const { user, play } = open();
  play.mockRejectedValueOnce(new Error("Unsupported format"));
  await user.click(screen.getByRole("button", { name: "Play pitch" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Playback failed");
  expect(screen.getByRole("link", { name: /MP4 directly/ })).toHaveAttribute("href", "/media/auris-ipo.mp4");
  expect(screen.getByRole("link", { name: "Transcript" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(play).toHaveBeenCalledTimes(2);
});
