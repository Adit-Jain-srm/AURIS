import { useEffect, useRef, useState, type MouseEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowDown, ArrowRight, ArrowUpRight, FileSearch, Menu, X } from "lucide-react";
import { Contours } from "../landing/Contours";
import Logo from "../landing/Logo";
import Outputs from "../landing/Outputs";
import Proof from "../landing/Proof";
import { useFilm } from "../landing/useFilm";
import Magnifier from "../magnifier/Magnifier";
import "./landing.css";

export default function Landing() {
  const root = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const [menu, setMenu] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const navigate = useNavigate();
  useFilm(root);

  useEffect(() => {
    if (!leaving) return;
    const timer = window.setTimeout(() => {
      void navigate("/dashboard");
    }, 430);
    const resume = () => setLeaving(false);
    window.addEventListener("pageshow", resume);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("pageshow", resume);
    };
  }, [leaving, navigate]);

  function enter(event: MouseEvent<HTMLAnchorElement>) {
    if (
      event.button !== 0 ||
      event.ctrlKey ||
      event.metaKey ||
      event.shiftKey ||
      event.altKey ||
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
    )
      return;
    event.preventDefault();
    setMenu(false);
    setLeaving(true);
  }
  return (
    <div className={`film${leaving ? " leaving" : ""}`} ref={root}>
      <a href="#method" className="skip">
        Skip to example
      </a>
      <header
        className={`mast${menu ? " expanded" : ""}`}
        onKeyDown={(e) => {
          if (e.key === "Escape" && menu) {
            setMenu(false);
            toggle.current?.focus();
          }
        }}
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget)) setMenu(false);
        }}
      >
        <div className="story-width">
          <Logo />
          <button
            type="button"
            ref={toggle}
            className="menu-toggle"
            aria-controls="film-nav"
            aria-expanded={menu}
            aria-label={menu ? "Close menu" : "Open menu"}
            onClick={() => setMenu(!menu)}
          >
            {menu ? <X /> : <Menu />}
          </button>
          <nav aria-label="Main" id="film-nav" className="film-links" onClick={() => setMenu(false)}>
            <a href="#overview">Overview</a>
            <a href="#method">How it works</a>
            <a href="#outputs">Deliverables</a>
          </nav>
          <Link className="desk-link" to="/dashboard" onClick={enter}>
            Open workbench <ArrowUpRight size={17} />
          </Link>
        </div>
      </header>
      <main>
        <section id="overview" aria-labelledby="intro-title">
          <div className="hero-stage">
            <div className="engraving" aria-hidden="true">
              <Contours />
              <Contours reverse />
            </div>
            <div className="hero-content story-width">
              <div className="hero-copy">
                <div className="edition">
                  <span className="starburst" aria-hidden="true" />
                  AUreka Hackathon <span className="edition-slash">/</span> PS 02
                </div>
                <h1 id="intro-title">
                  IPO appraisal,
                  <br />
                  <span>fully traceable.</span>
                </h1>
                <p>
                  Turn offer documents into a working spreadsheet and a draft investment committee note. Trace
                  every figure back to its source.
                </p>
                <div className="hero-actions">
                  <Link className="action" to="/dashboard" onClick={enter}>
                    {leaving ? "Opening…" : "Open workbench"} <ArrowRight size={21} />
                  </Link>
                  <a href="#method" className="demo-link">
                    <FileSearch size={20} /> Explore example
                  </a>
                </div>
              </div>
              <div className="hero-art">
                <Magnifier />
              </div>
              <div className="hero-base">
                <a href="#method">
                  <span>
                    <ArrowDown size={17} />
                  </span>{" "}
                  Scroll to explore
                </a>
                <span className="sample-caption">
                  Fig. 01 <i /> Synthetic price band notice
                </span>
              </div>
            </div>
          </div>
        </section>
        <Proof />
        <Outputs />
      </main>
      {leaving && <div className="page-turn" aria-hidden="true" />}
    </div>
  );
}
