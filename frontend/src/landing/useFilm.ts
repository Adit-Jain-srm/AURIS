import { useLayoutEffect, type RefObject } from "react";

// The scroll position owns the paper and the highlight. No timer advances the story.
export function useFilm(root: RefObject<HTMLDivElement | null>) {
  useLayoutEffect(() => {
    const el = root.current!;
    const hero = el.querySelector<HTMLElement>(".hero-stage")!;
    const paper = el.querySelector<HTMLElement>(".paper-pose")!;
    const intro = el.querySelector<HTMLElement>("#overview")!;
    const proof = el.querySelector<HTMLElement>("#method")!;
    const outputs = el.querySelector<HTMLElement>("#outputs")!;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    const fine = window.matchMedia?.("(pointer: fine) and (min-width: 1024px)");
    const clamp = (n: number) => Math.min(1, Math.max(0, n));
    let frame = 0;
    let measure = true;
    let height = 1;
    let duration = 1;
    let end = 0;
    let width = 0;
    let headerHeight = 0;
    let scrollLimit = 0;
    let px = 0,
      py = 0;
    let hide: boolean | undefined;
    const mast = el.querySelector<HTMLElement>(".mast")!;
    const links = Array.from(el.querySelectorAll<HTMLAnchorElement>(".film-links a"));
    let current = -1;

    function render() {
      frame = 0;
      if (measure) {
        measure = false;
        width = window.innerWidth;
        height = Math.max(1, intro.offsetHeight);
        duration = Math.max(1, proof.offsetHeight);
        end = outputs.offsetTop;
        headerHeight = mast.offsetHeight;
        scrollLimit = document.documentElement.scrollHeight;
      }
      const y = Math.max(0, window.scrollY);
      const progress = clamp(y / height);
      const phase = clamp((y - height + window.innerHeight * 0.7) / duration);
      const chapter =
        y + window.innerHeight >= scrollLimit - 3 || y >= end - window.innerHeight * 0.33
          ? 2
          : y >= height - window.innerHeight * 0.33
            ? 1
            : 0;
      if (current !== chapter) {
        current = chapter;
        links.forEach((a, i) =>
          i === current ? a.setAttribute("aria-current", "location") : a.removeAttribute("aria-current"),
        );
      }
      mast.classList.toggle("solid", y > 20);
      const hidden = y > 0 && height - y <= headerHeight && !hero.querySelector("dialog[open]");
      if (hide !== hidden) {
        hero.inert = hidden;
        hero.style.visibility = hidden ? "hidden" : "visible";
        hero.classList.toggle("covered", hidden);
        hide = hidden;
      }
      const still = reduced?.matches;
      intro.style.setProperty("--sp", String(still ? 0 : progress));
      proof.style.setProperty("--sp", String(still ? 1 : phase));
      paper.style.setProperty("--rx", (still || !fine?.matches ? 0 : py) + "deg");
      paper.style.setProperty("--ry", (still || !fine?.matches ? 0 : px) + "deg");
    }
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(render);
    };
    const resize = () => {
      measure = true;
      schedule();
    };
    const viewport = () => {
      if (fine?.matches || width !== window.innerWidth) resize();
    };
    const move = (e: PointerEvent) => {
      if (!fine?.matches || reduced?.matches || e.buttons || hide) return;
      px = (e.clientX / width - 0.5) * 10;
      py = (0.5 - e.clientY / height) * 8;
      schedule();
    };
    const rest = () => {
      px = py = 0;
      schedule();
    };
    // The browser cannot scroll a fixed control out from under the next chapter.
    const revealControl = (event: FocusEvent) => {
      const target = event.target;
      if (!(target instanceof HTMLElement) || target.closest("dialog") || !target.matches(":focus-visible"))
        return;
      const bounds = target.getBoundingClientRect();
      if (
        getComputedStyle(hero).position === "fixed" &&
        bounds.bottom + 6 > proof.getBoundingClientRect().top
      ) {
        window.scrollTo({ top: 0, behavior: "instant" });
      } else if (bounds.top < headerHeight + 6) {
        target.scrollIntoView?.({ block: "center", behavior: "instant" });
      }
    };
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(resize);
    for (const part of [intro, proof, outputs]) observer?.observe(part);
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", viewport);
    window.addEventListener("pageshow", resize);
    hero.addEventListener("pointermove", move);
    hero.addEventListener("pointerleave", rest);
    hero.addEventListener("focusin", revealControl);
    reduced?.addEventListener("change", resize);
    fine?.addEventListener("change", resize);
    if (window.location.hash) {
      const target = document.getElementById(window.location.hash.slice(1));
      target?.scrollIntoView?.({ behavior: "instant" });
    }
    render();
    return () => {
      observer?.disconnect();
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", viewport);
      window.removeEventListener("pageshow", resize);
      hero.removeEventListener("pointermove", move);
      hero.removeEventListener("pointerleave", rest);
      hero.removeEventListener("focusin", revealControl);
      reduced?.removeEventListener("change", resize);
      fine?.removeEventListener("change", resize);
    };
  }, [root]);
}
