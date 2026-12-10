# Team Host, Study Tracker & Offline Sync

Zeal runs just as smoothly for a solo programmer as for a multi-role clinical programming team on a single host.

## Accounts, Roles & Access Control

With no accounts created, the host is open for solo use (all pages and the tracker are unlocked). Once the first **administrator** account is created—either on `/login` from the host machine or via `python3 -m zeal admin create ada --role admin`—authentication is enabled for the team.

| Role | Permissions |
|---|---|
| **Administrator** | Full control: accounts, roles, access policy, session length, activity log, plus all Lead capabilities |
| **Lead** | Manage tracker columns and rows, edit every cell, set FL/SL assignments, import spreadsheets, load datasets |
| **Programmer** | Edit tracker cells for rows assigned to them (FL or SL) without changing assignments; full access to canvas, analysis pages, and data loading |
| **Viewer** | Read-only access across all pages and tracker views |

### Access Modes

Administrators can choose between:
- **Every page behind login** (default)
- **Team pages only** (`/tracker`, `/dashboard`, `/admin` require login while analysis pages stay open)

Setting `ZEAL_ACCESS=login` or `ZEAL_ACCESS=open` in the environment overrides the stored setting.

### Security & Persistence

- **Durable sessions**: Sessions are persisted in SQLite (`instance/zeal.db`, or `ZEAL_STATE_DIR`) alongside accounts and tracker rows, so server restarts do not log users out.
- **Credential hardening**: Passwords use salted PBKDF2-SHA256 (240,000 iterations). Session cookies are `HttpOnly` and `SameSite=Lax`, and only the token digest is stored server-side. Five failed login attempts lock an account for five minutes.
- **CSRF & HTTPS**: State-changing requests require the `X-Zeal: 1` header. Serve directly with `--cert cert.pem --key key.pem` or set `ZEAL_COOKIE_SECURE=1` behind a TLS reverse proxy to mark cookies `Secure`.
- **Unified Suite SSO**: `/protocols` (`packages/protocol_tracker`) shares Zeal's session via `ZEAL_ROLE_MAP` (`admin`/`lead` → `lead`, `programmer` → `programmer`, `viewer` → `viewer`) and stores its state in `instance/protocol_tracker.db`.

| Login & session management | Admin accounts & roles |
|---|---|
| ![Login screen](demo/08-login.png) | ![Admin accounts](demo/12-admin-accounts.png) |

---

## Collaborative Study Tracker (`/tracker`)

`/tracker` is a live, spreadsheet-grade deliverable tracker shared by the whole team:

- **Structured clinical columns**: Type, Title, Output (deep-linked directly to its template on `/canvas`), FL (first-line programmer), SL (second-line QC programmer), QC need, Status, Priority, Risk, Due date, Notes—plus custom columns added by any lead (text, number, date, choice, person, yes/no, link, output).
- **Spreadsheet ergonomics**: Arrow navigation, `Enter`, `Tab`, `Delete`, `Ctrl/Cmd+C`, `V`, and `Z`.
- **Smart paste & Excel round-trip**: Paste directly from Excel, Google Sheets, or LibreOffice. Header rows map automatically by name (*Programmer* → FL, *QC programmer* → SL, etc.), and unknown columns are created automatically. Exporting to CSV or Excel (with row history), editing externally, and re-importing updates matching rows in place.
- **Data safety**: Out-of-schema values are preserved and flagged rather than silently dropped. Optimistic concurrency prevents overwriting a cell modified by a teammate since you loaded it (their value is shown and your attempt is recorded in the activity log).
- **Live presence & cursors**: Avatars in the top bar show who has the tracker open, colored cell highlights display teammates' live cursors (with a pencil indicator while typing), and the header **Team** menu lists everyone online. Changes sync across clients every few seconds.

| Live cursors & team presence | Paste / import from Excel |
|---|---|
| ![Tracker presence](demo/09-tracker-presence.png) | ![Tracker paste import](demo/10-tracker-paste-import.png) |

---

## Dashboard (`/dashboard`) & Activity Log (`/admin`)

- **`/dashboard`**: Real-time study overview covering done, open, late, due this week, waiting for QC, and open risks; breakdowns by status, type, QC need, and priority; a Risk × Priority matrix; progress over time; programmer workload (FL vs. SL); arbitrary column-by-column cross-tabs; and a personal *"Mine"* view.
- **`/admin`**: Manage user accounts (including one-time temporary passwords forced to change on first login), configure access and session timeouts, and audit logins, account updates, and cell-level tracker changes.

| Study dashboard | Admin activity log |
|---|---|
| ![Study dashboard](demo/11-dashboard.png) | ![Admin activity log](demo/13-admin-activity.png) |

---

## Offline Mode & Card-by-Card Sync

Running `python3 -m zeal offline` embeds a snapshot of the team's tracker from SQLite (`--tracker zeal.db|x.json|none`) directly into the standalone `index.html`.

1. **Work anywhere**: Edit tracker cells and review the dashboard in the offline HTML file—changes stay safely in browser storage.
2. **Export deltas**: Click **Sync** in the offline page to download your changes.
3. **Resolve card-by-card**: On the live host, open **Tracker › Sync**. Each changed cell appears as a side-by-side comparison card (**A**: offline value vs. **B**: current host value). Conflicts where the host also changed are explicitly highlighted so you decide which value wins.
4. **Pull host updates offline**: Use **Export › For the offline page** on the host and import it into `index.html` using the same card flow.

| Offline tracker | Card-by-card conflict sync |
|---|---|
| ![Offline tracker](demo/17-offline-tracker.png) | ![Sync cards](demo/14-sync-cards.png) |
