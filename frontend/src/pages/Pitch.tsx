import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowDownToLine, ArrowUpRight, BookOpen, ChartNoAxesCombined, FileStack,
  FileText, FolderOpen, Play, Presentation, SquareCode,
} from "lucide-react";
import Logo from "../landing/Logo";
import "./pitch.css";

const film = "/media/auris-ipo.mp4";
const repo = "https://github.com/Adit-Jain-srm/AURIS";
const docs = repo + "/blob/main/Docs/";
const resources = [
  { name: "Pitch deck", detail: "13 slides · PowerPoint", href: docs + "AURIS-pitch-deck.pptx", icon: Presentation },
  { name: "GitHub repository", detail: "Source code and setup", href: repo, icon: SquareCode },
  { name: "Demo guide", detail: "Analyst and reviewer exercises", href: docs + "demo-questions.md", icon: BookOpen },
  { name: "Documentation", detail: "Calculations, policy and review", href: repo + "/tree/main/Docs", icon: FolderOpen },
  { name: "Sample reports", detail: "Workbook, committee note and audit", href: "/#outputs", icon: FileStack },
  { name: "Evaluation scorecard", detail: "Accuracy, timing and limitations", href: docs + "evaluation-scorecard.md", icon: ChartNoAxesCombined },
];

// The final edit runs at 30 fps. Keep the frame boundaries with the chapter names.
const chapters = [
  { frame: 0, title: "The price discrepancy" },
  { frame: 1014, title: "Reading the documents" },
  { frame: 2765, title: "Correcting the draft" },
  { frame: 4112, title: "Valuation and policy" },
  { frame: 5800, title: "Reviewer sign-off" },
  { frame: 6647, title: "Reports and audit trail" },
  { frame: 7746, title: "Results and timing" },
];

function timestamp(frame: number) {
  return Math.floor(frame / 1800) + ":" + String(Math.floor(frame / 30) % 60).padStart(2, "0");
}

export default function Pitch() {
  const player = useRef<HTMLVideoElement>(null);
  const [started, setStarted] = useState(false);
  const [failed, setFailed] = useState(false);
  const [current, setCurrent] = useState(0);

  function play(frame: number) {
    const video = player.current!;
    if (video.error) video.load();
    setFailed(false);
    if (frame || started) video.currentTime = frame / 30;
    setStarted(true);
    void video.play().catch((error: Error) => {
      if (error.name !== "AbortError") setFailed(true);
    });
    const bounds = video.getBoundingClientRect();
    if (bounds.top < 0 || bounds.bottom > window.innerHeight) video.scrollIntoView({ block: "center" });
    video.focus({ preventScroll: true });
  }

  return (
    <div className="pitch">
      <header>
        <div className="pitch-width">
          <Logo />
          <nav aria-label="Main">
            <Link to="/">Overview</Link>
            <Link to="/dashboard" className="pitch-cta">Open workbench <ArrowUpRight size={17} aria-hidden /></Link>
          </nav>
        </div>
      </header>
      <main className="pitch-width">
        <p className="pitch-edition">AUreka Hackathon <span>/</span> PS 02</p>
        <h1>From IPO filings to <span>sign-off.</span></h1>
        <div className="pitch-screening">
          <div>
            <div className="pitch-player">
              <video
                aria-label="AUris IPO appraisal walkthrough with English captions"
                ref={player}
                src={film}
                poster="/media/auris-poster.webp"
                playsInline
                controls={started}
                tabIndex={started ? 0 : -1}
                preload="none"
                onError={() => setFailed(true)}
                onPlaying={() => setFailed(false)}
                onTimeUpdate={(event) => {
                  const time = event.currentTarget.currentTime;
                  setCurrent(chapters.findLastIndex((chapter) => chapter.frame / 30 <= time));
                }}
              />
              {!started && (
                <button type="button" aria-label="Play pitch" onClick={() => play(0)}>
                  <Play fill="currentColor" aria-hidden />
                </button>
              )}
            </div>
            {failed && (
              <p role="alert">
                Playback failed. <button type="button" onClick={() => play(0)}>Retry</button> or{" "}
                <a href={film}>open the MP4 directly</a>.
              </p>
            )}
            <div className="pitch-tools">
              <span>5:12 · English captions</span>
              <a href="/media/auris-transcript.txt"><FileText size={16} aria-hidden />Transcript</a>
              <a href={film} download="AUris-pitch.mp4"><ArrowDownToLine size={16} aria-hidden />Download</a>
            </div>
          </div>
          <section className="pitch-chapters" aria-label="Video chapters">
            <h2>Chapters</h2>
            {chapters.map(({ frame, title }, index) => (
              <button type="button" key={frame} onClick={() => play(frame)}
                aria-current={index === current ? "time" : undefined}>
                <span>{timestamp(frame)}</span>{title}
              </button>
            ))}
          </section>
        </div>
        <section className="pitch-resources" aria-labelledby="pitch-resources">
          <h2 id="pitch-resources">Project resources</h2>
          <div>
            {resources.map(({ name, detail, href, icon: Icon }) => (
              <a href={href} key={name} target="_blank" rel="noopener noreferrer">
                <Icon size={23} aria-hidden />
                <span><strong>{name}</strong>{detail}</span>
                <ArrowUpRight size={18} aria-hidden />
              </a>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}
