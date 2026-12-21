import Logo from "../landing/Logo";
import LoaderSheet from "./LoaderSheet";
import "./pageloader.css";

/** The first load has nothing around it: a page being read, in the middle of the screen. */
export default function PageLoader() {
  return (
    <div className="page-loader" role="status">
      <Logo />
      <LoaderSheet />
      <p className="loader-title">Loading your workspace…</p>
      <p className="loader-sub">Every figure, traced to its page.</p>
      <span className="loader-bar" aria-hidden="true" />
    </div>
  );
}
