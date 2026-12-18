import { Link, useLocation } from "react-router-dom";
import Brand from "../Brand";

export default function Logo() {
  const { pathname } = useLocation();
  const mark = (
    <>
      <img src="/auris.svg" width="38" height="42" alt="" />
      <Brand text="AUris" />
    </>
  );
  return pathname === "/" ? (
    <a href="#overview" aria-label="AURIS home" className="identity">
      {mark}
    </a>
  ) : (
    <Link to="/" aria-label="AURIS home" className="identity">
      {mark}
    </Link>
  );
}
