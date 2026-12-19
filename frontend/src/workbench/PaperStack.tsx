// A blank appraisal form with a highlighter. No example figures in the live workspace.
export default function PaperStack() {
  return (
    <div className="paper-art" aria-hidden="true">
      <div className="file-cover" />
      <div className="file-back" />
      <div className="file-top">
        <div className="file-tab" />
        <svg viewBox="0 0 180 230" fill="none">
          <path d="M18 22h10l-6 11H12zM27 29l3-6 6 10h-7z" fill="#38b6f8" />
          <text x="43" y="31" fontFamily="var(--mono)" fontSize="9" letterSpacing="1" fill="#333333">
            IPO APPRAISAL
          </text>
          <path d="M16 46H164" stroke="#d4d6d8" />
          <path d="M16 62H118M16 71H86" stroke="#333333" strokeWidth="4" />
          <g stroke="#d2d4d6" strokeWidth="3">
            <path d="M16 89h138M16 97h119M16 105h137M16 113h84M16 186h138M16 194h102M16 202h130" />
          </g>
          <path d="M13 99l114-1 4 10-118 2z" fill="#ffda74" />
          <path d="M16 105h109" stroke="#926337" strokeWidth="2" />
          <rect x="15" y="129" width="149" height="42" rx="4" fill="#e7f2f9" />
          <path d="M23 140h32m-32 10h30m-30 10h24" stroke="#a8adaf" strokeWidth="3" />
          <path d="M67 140h56m-56 10h74m-74 10h41" stroke="#38b6f8" strokeWidth="3" />
        </svg>
      </div>
      <div className="pencil">
        <span />
      </div>
    </div>
  );
}
