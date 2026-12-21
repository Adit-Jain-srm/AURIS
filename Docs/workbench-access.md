# Workbench access

[Try the exercises](https://auris-red.vercel.app/dashboard) · [Walkthrough](demo-questions.md) · [Local setup](development.md)

The guest cases use seven synthetic Example Optics files. Both start from a separate copy
of a prepared run. An analyst's submission never becomes the reviewer's case. For a shared
handoff, use two staff accounts on the same private backend.

| Workspace | Start here | What you can do |
| --- | --- | --- |
| Analyst exercise | **Enter as analyst** | Correct the anchor price, record a policy decision and submit |
| Reviewer exercise | **Enter as reviewer** | Inspect a separate submission, approve or reject, and check the audit history |
| Shared staff installation | **Staff sign in** | Work on the same appraisal from separate profiles |
| [Snapshot](https://auris-red.vercel.app/dashboard?snapshot=1) | Open the static link | Inspect the example without saving changes |

**End session & switch role** discards the active exercise. Download the audit ZIP first.

## Staff accounts

A fresh installation has no staff passwords or approvers. The public exercise picker works
without them. To enable the shared workspace, choose a distinct lowercase ID for each person.

1. From `backend/`, run `python -m app.accounts` for each staff member in a private
   terminal. Enter the account ID and a unique password of 15–256 characters at the prompts.
   The command prints a one-entry JSON map with a salted scrypt verifier.
2. Combine those entries into one JSON object in `AURIS_STAFF_PASSWORDS` in the
   git-ignored repository-root `.env` or a server secret store. Keep even the verifiers
   private. Never place staff credentials in a Vite variable, Git, a ticket or chat.
3. Put only the IDs of the independent approvers in `AURIS_AUTHORIZED_APPROVERS`.
   For example, if the two account IDs are `analyst.a` and `checker.b`, use
   `AURIS_AUTHORIZED_APPROVERS=["checker.b"]`. An empty list prevents staff approval.
   A name on the list still needs a matching account and password to sign in.
4. For staff-only use, set `AURIS_GUEST_ACCESS=false`. Use HTTPS and
   `AURIS_ENV=production` when serving beyond loopback. Restart the API after any change.
   With Compose run `docker compose up -d --build backend frontend`.
5. Open the workbench and choose **Staff sign in**. Use separate browser profiles for
   simultaneous sign-ins. Tabs in the same profile share a session.

| Action | Staff analyst | Configured staff reviewer |
| --- | --- | --- |
| Inspect runs, sources, drafts and decision history | Yes | Yes |
| Upload, extract, correct, recalculate and submit | Yes | No |
| Approve or reject another person's unchanged submission | No | Yes |
| Release after a valid approval with no blockers | No | Yes |

Each sign-off needs a reason. A change to covered content invalidates approval.
Remove an account, rotate its verifier or change its role and restart the API to invalidate
the corresponding session. There is no shared default password, self-registration or password
recovery service. Use the same configuration on each process. The private backend uses a
single persistent SQLite session file (`AURIS_SESSION_DB`) separate from the appraisal
database. Compose mounts this under `/data/auth`. Use one host for this configuration.

## Sessions and exercises

- The browser obtains capabilities from `GET /api/session`. Start an exercise with
  `POST /api/session/guest` and a JSON `role` of `analyst` or `reviewer`. Staff use
  `POST /api/session/login` with `account` and `password`. End either session with
  `POST /api/session/logout`. All writes require `X-Auris-Request: 1` and the workbench
  sends requests to its own origin. Never use a supplied actor as proof of identity.
- The server stores a digest of the opaque cookie. Cookies are HttpOnly, SameSite Strict
  and Secure in production. Guest access lasts two hours and staff access eight hours.
  Sign-in attempts are limited per account and client address. Sign-out or switching removes
  the previous session. Expired sessions are ignored immediately and cleaned up on session creation.
- Each exercise opens a temporary database from a server-owned seed or the session's last
  saved revision. Only the assigned reviewer can decide the prepared submission in that copy.
  Real staff permissions and storage never enter the exercise. Simultaneous writes to the
  same revision return a conflict. Refresh before retrying. A case is limited to 100 saved
  actions and a 1.5 MB encoded snapshot. Download the audit before reset or expiry.
- Rebuild the seeds after schema or packet changes with `python -m app.devtools.scenarios`
  from `backend/` with the OCR dependencies installed. It checks the fixture bytes against
  the synthetic generator before ingestion. Commit only the two `.sqlite.gz` seeds and
  `documents.zip` under `backend/app/scenarios/`. Never copy a working database there.

## Live review

Open the same staff run in separate analyst and reviewer profiles. In the role menu,
**Live updates connected** means the browser has received a revision from the authenticated
`GET /api/session/events` stream. The stream sends an opaque session tag and a revision
counter. Each change causes the active workbench views to fetch the latest authorised data.
An approval can appear in another tab without reloading the page. Signing out cancels updates.

- Staff processes on one host share a counter in the session database. A successful ORM
  commit increments it, including jobs that finish in the background. A rollback does not.
  Direct database edits outside the app do not publish notifications.
- Guest revisions belong exclusively to one exercise. Other guests and the staff database
  cannot change them. Use two tabs in the same profile to watch one case update.
- A connection starts at the latest revision and cycles after about 50 seconds. A heartbeat
  arrives about every 12 seconds. Backend checks run every second locally and every four
  seconds on hosted exercises. If streaming is unavailable, the browser uses
  `GET /api/session/version` every five seconds. Existing in-progress extraction polls
  continue. The static snapshot has no live connection.
- The dashboard prioritises submissions awaiting a reviewer and rejections awaiting an analyst.
  Run list labels describe recorded sign-off events. Before deciding, open the run to inspect
  the current evidence, decision history and release eligibility.
- The sign-off API checks the version of the draft and the submission history while holding
  the run lock. If the draft changes during review, inspect the new version and enter a fresh
  reason. Do not automatically replay the original decision.

## Vercel

The hosted function always uses synthetic cases, including for any explicitly configured
staff sign-in. Keep real documents, operational staff credentials and release work on the
private backend. No staff credentials are needed for the public exercises.

1. Use the `frontend/` project root with access to source files outside the root enabled.
   The build command `npm run build:demo` stages the Python source and synthetic files
   under `_server/` for the function. Only `dist/` goes into the static site.
2. Set server-only `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` for a dedicated evaluation
   database. Use separate databases for preview and production. Redeploy after connecting
   storage. The function creates its `auris_sessions` table on first use. Without these
   variables the interactive API returns 503 and the workbench offers a retry and a link
   to the read-only sample. Only `/dashboard?snapshot=1` requests the sample explicitly.
   Old `?snapshot=auto` links check for live access again.
3. Verify on a preview before enabling production. Check both cases in separate browser
   profiles, refresh after saving, inspect the audit ZIP and confirm that uploads and release
   are unavailable. Test a second reviewer session to check that it starts undecided.

`npm run preview` serves static files only. For local interaction run the frontend dev server
and the backend in the [development instructions](development.md#run-the-api).
For just the two cases, the lighter backend command is
`uvicorn app.web:evaluation_app --factory --host 127.0.0.1 --port 8000` from `backend/`.
It uses local session storage, ignores dotenv files and needs no cloud account.
