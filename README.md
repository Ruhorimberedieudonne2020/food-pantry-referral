# Food Pantry Referral Guide

**CSC/DA/AI 410/510 · Cloud Computing · Fall 2026 Final Project**
Student: Dieudonne Ruhorimbere

A volunteer turns a neighborhood and a pickup time into a checked referral sheet, written by an open-weight model served privately with vLLM on AWS.

> **Status:** deployed on AWS (us-east-1) and verified on December 11, 2026. All deployment checks passed; results, measurement, and screenshots are below.

---

## Proposal

*(Full version, with the request flows written out: [Food_Pantry_Referral_Proposal.pdf](Food_Pantry_Referral_Proposal.pdf).)*

### The user and the problem

**User:** a volunteer at a campus food-security desk.

**Task:** someone who needs groceries gives the volunteer a neighborhood and a time they can pick up food. The volunteer has to hand them a short referral sheet: which pantry is open then, its address and phone number, what to bring, and how to get in.

**Why it is hard today:** the pantry directory is a spreadsheet, and the volunteer has to use it while the person waits. Hours vary by day and time, so a pantry in the right neighborhood can still be closed. Matching rows have to be rewritten into plain language by hand, which makes it easy to copy a wrong phone number or the wrong pantry. The finished sheet is lost when the shift ends, so the next call starts from scratch.

### One example

1. **The volunteer enters** area `Northwest DC` and pickup window `Monday, 9:00 a.m. or later`.
2. **The app filters the directory** in the database. Only pantries in that area whose hours overlap the window are kept:

   | Pantry | Area | Hours | Phone | Result |
   |---|---|---|---|---|
   | Bread for the City Northwest | Northwest DC | Mon 9:00 a.m.-3:00 p.m. | 202-265-2400 | **Kept** |
   | Martha's Table Market at The Maycroft | Northwest DC | Mon 11:00 a.m.-4:00 p.m. | 202-328-6608 | **Kept** |
   | Cardinal Cupboard (CUA, McMahon Hall) | Northeast DC (CUA campus) | Mon 1:00-5:00 p.m. | 202-319-5575 | Dropped: wrong area |
   | Bread for the City Southeast | Southeast DC | Mon 9:00 a.m.-3:00 p.m. | 202-265-2400 | Dropped: wrong area |

   *(Real DC pantries from their public listings, checked December 11, 2026. Hours change, so the sheet always tells the person to call first. Sources are under [Directory data](#directory-data).)*

3. **The model writes the sheet.** Only the two kept rows go to the private vLLM server, one request per pantry, sent at the same time. Each row is sent with its phone written as "Call 703-…", which the small model copies reliably. If a paragraph still comes back without the pantry's name, address, phone, or opening time, the app asks once more for that pantry only and keeps the more complete answer. The model rewrites each pantry's row as a plain-language paragraph. The app adds the count line, the numbering in opening order, and the date line. This is actual output from the private vLLM server on AWS (all automatic checks passed):

   > 2 pantries near Northwest DC are open on Monday.
   >
   > 1. Bread for the City Northwest: Monday, 9:00 a.m. to 3:00 p.m., at 1525 7th St NW. Call 202-265-2400. Bring a cart or reusable bags if possible. Start at the Food Check-in desk. Groceries once per month.
   > 2. Martha's Table Market at The Maycroft: Monday, 11:00 a.m. to 4:00 p.m., at 1474 Columbia Road NW. Call 202-328-6608. Bring a photo ID and proof of address. Free groceries with fresh fruits and vegetables.
   >
   > These hours were last checked on December 11, 2026. If you can, call before you go.

4. **The volunteer uses the output to finish the task.** The kept rows stay on screen next to the draft, and the volunteer checks each address, time, and phone number against them. If anything doesn't match, they press **Discard**. If it all matches, they press **Save** and hand the sheet to the person. The saved sheet is still on their account after they log out and after the app restarts, so the next call does not start from scratch.

### Directory data

The directory holds real food pantries across the DMV that Catholic University students can reach, because students live in DC, Maryland, and Virginia: the campus pantry, four free grocery sites in DC, 15 walk-in pantries in Maryland (Montgomery and Prince George's counties), and 18 in Northern Virginia (Arlington, Alexandria, Fairfax). Each opening day is one row (94 rows, 38 pantries, 8 areas); the Directory page shows one row per pantry. The details come from the organizations' own pages and from official county lists (Montgomery County's 2026 "Grab 'n' Go" walk-in list, the Prince George's County Council food list, Arlington County's February 2026 food assistance flyer, and Alexandria's January 2026 Food Resource Directory) where they could be read, and from public food-help listings otherwise. Hours change, so every sheet ends with "call before you go", and the desk should re-check the rows each semester (`python -m pantry.cli seed-directory` reloads [pantry/seed_directory.json](pantry/seed_directory.json)).

| Pantry | Address | Hours in the directory | Phone | Source |
|---|---|---|---|---|
| Cardinal Cupboard (CUA Campus Ministry) | McMahon Hall, Room B05, 620 Michigan Ave NE | Mon-Fri 1-5 p.m. during the semester (closed in summer) | 202-319-5575 (Campus Ministry) | [Campus Ministry page](https://ministry.catholic.edu/serve/charitable-services/cardinal-cupboard/index.html) (location), [Lemontree listing](https://www.foodhelpline.org/resources/the-cardinal-cupboard) (hours), [Campus Ministry contact](https://ministry.catholic.edu/about-us/contact-us/index.html) (phone) |
| Bread for the City Northwest | 1525 7th St NW | Mon-Thu 9 a.m.-3 p.m. | 202-265-2400 | [breadforthecity.org/food](https://breadforthecity.org/food/) |
| Bread for the City Southeast | 1700 Marion Barry Ave SE | Mon-Thu 9 a.m.-3 p.m. | 202-265-2400 | [breadforthecity.org/food](https://breadforthecity.org/food/) |
| Martha's Table Market at The Maycroft | 1474 Columbia Road NW | Mon-Fri 11 a.m.-4 p.m. | 202-328-6608 | [marthastable.org/markets](https://marthastable.org/markets/) |
| Martha's Table Market at The Commons | 2375 Elvans Road SE | Mon-Fri 11 a.m.-4 p.m. | 202-328-6608 | [marthastable.org/markets](https://marthastable.org/markets/) |
| Ager Road United Methodist Church Pantry | 6301 Ager Rd, Hyattsville, MD 20782 | Thu 9-11 a.m. | 301-422-2131 | [Prince George's County Council food list](https://pgccouncil.us/1167/Food-Distribution-Services) |
| Church of the Living God Pantry | 1417 Chillum Rd, Hyattsville, MD 20782 | Sat 10 a.m.-12 p.m. | 301-559-8893 ext. 109 | [Prince George's County Council food list](https://pgccouncil.us/1167/Food-Distribution-Services) |
| College Park Community Food Bank | 3621 Campus Drive, College Park, MD 20740 | Sat 9:30-11 a.m. | 301-364-4931 | [collegeparkfoodbank.com](http://www.collegeparkfoodbank.com/) (hours, no papers needed), [Prince George's County Council food list](https://pgccouncil.us/1167/Food-Distribution-Services); phone from food-help listings |
| Community Outreach and Development CDC | 4719 Marlboro Pike, Capitol Heights, MD 20743 | Mon-Fri 9 a.m.-5 p.m. | 301-735-0121 | [Prince George's County Council food list](https://pgccouncil.us/1167/Food-Distribution-Services) |
| United Communities Against Poverty | 1400 Doewood Lane, Capitol Heights, MD 20743 | Mon-Fri 9:30 a.m.-2:30 p.m. | 301-322-5700 | [Prince George's County Council food list](https://pgccouncil.us/1167/Food-Distribution-Services) |
| St. Camillus Food Pantry | 1500 St Camillus Dr, Silver Spring, MD 20903 | Fri 4-6 p.m., Sat 10 a.m.-12 p.m. | 301-434-8400 (parish office) | [stcamillusfoodpantry.org](https://www.stcamillusfoodpantry.org/contact), [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| Adventist Community Services of Greater Washington | 501 Sligo Ave, Silver Spring, MD 20910 | Mon-Thu 10 a.m.-12 p.m. | 301-585-6556 | [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| AfriThrive Food Distribution | 3132 Bel Pre Road, Silver Spring, MD 20906 | Fri 9-11 a.m. | 240-706-1517 | [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| American Diversity Group Food Distribution | 12214 Plum Orchard Drive, Silver Spring, MD 20904 | Sat and Sun 10 a.m.-12 p.m. | 240-330-9421 | [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| First Baptist Church of Silver Spring | 828 Wayne Avenue, Silver Spring, MD 20910 | Sat 10 a.m.-12 p.m. | 301-754-1100 | [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| Iglesia Cristiana Canaan | 8609 Greenwood Ave, Takoma Park, MD 20912 | Fri 4:30-6:30 p.m., Sun 8:30-9:30 a.m. | 301-330-0222 (Nourish Now) | [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| City of Light Helping Hand Food Pantry | 520 Randolph Road, Silver Spring, MD 20904 | Sun 12-2:30 p.m. | 301-467-6646 | [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| Catholic Charities Montgomery County Family Center | 12247 Georgia Avenue, Silver Spring, MD 20902 | Tue and Thu 9-11:30 a.m. and 1-3:30 p.m. (not the first Tue/Thu) | 301-942-1790 | [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| People's Community Baptist Church | 31 Norwood Road, Silver Spring, MD 20905 | Wed 1:30-2:30 p.m. | 301-330-0222 (Nourish Now) | [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| Rainbow Community Development Center | 2120-A Industrial Parkway, Silver Spring, MD 20904 | Wed 9-11 a.m. | 301-625-2561 | [Montgomery County Grab 'n' Go list (2026)](https://assets.montgomerycountymd.gov/files/2026-06/Grab%20%E2%80%98n%E2%80%99%20Go%20Food%20Resources_Downcounty.pdf) |
| Food for Others | 2938 Prosperity Ave, Fairfax, VA 22031 | Mon-Fri 9:30 a.m.-5 p.m. | 703-207-9173 | [foodforothers.org](https://foodforothers.org/) (Northern Virginia residents; emergency food needs a referral) |
| Arlington Food Assistance Center (headquarters) | 2708 S Nelson St, Arlington, VA 22206 | Mon-Fri 9 a.m.-1 p.m., Sat 8:30 a.m.-12:30 p.m. (also Tue/Thu 6-7 p.m.) | 571-384-1448 | [afac.org/get-groceries](https://afac.org/get-groceries/), [Arlington County food assistance flyer (Feb 2026)](https://www.arlingtonva.us/Government/Departments/DHS/Food-Assistance) (Arlington residents with a referral from 703-228-1300) |
| AFAC pickup sites: Arlington Mill, Gilliam Place, Westover at Fisher House, Gates of Ballston, Clarendon UMC | 909 S Dinwiddie St; 918 S Lincoln St; 5705 Washington Blvd; 4108 4th St N; 606 N Irving St | Mon 9:30-11:30 a.m.; Mon 4-5:30 p.m.; Wed 3:30-5 p.m.; Fri 11 a.m.-1 p.m.; Sat 8:30-10:30 a.m. | 571-384-1448 | [Arlington County food assistance flyer (Feb 2026)](https://www.arlingtonva.us/Government/Departments/DHS/Food-Assistance), [afac.org/get-groceries](https://afac.org/get-groceries/) |
| Our Lady Queen of Peace Food Pantry | 2700 19th Street S, Arlington, VA 22204 | Wed 8:30-11:30 a.m. | 703-979-5580 | [Arlington County food assistance flyer (Feb 2026)](https://www.arlingtonva.us/Government/Departments/DHS/Food-Assistance) |
| Arlington Bridge Builders | 790 S Carlin Springs Road, Arlington | Wed, Thu, Sat 11 a.m.-3 p.m. | 703-472-5227 | [Arlington County food assistance flyer (Feb 2026)](https://www.arlingtonva.us/Government/Departments/DHS/Food-Assistance) |
| St. George's Episcopal Church Food Pantry | 915 N Oakland Street, Arlington | Mon, Wed, Fri 12-1 p.m. | 703-525-8286 | [Arlington County food assistance flyer (Feb 2026)](https://www.arlingtonva.us/Government/Departments/DHS/Food-Assistance) |
| Mission: NOVA | 5401 7th Road S, Arlington | Tue and Fri 12-3:30 p.m. | 703-975-6584 | [Arlington County food assistance flyer (Feb 2026)](https://www.arlingtonva.us/Government/Departments/DHS/Food-Assistance) |
| St. Charles Catholic Church Food Pantry | 3304 Washington Blvd, Arlington | Tue 10 a.m.-12 p.m. | 703-527-5500 | [Arlington County food assistance flyer (Feb 2026)](https://www.arlingtonva.us/Government/Departments/DHS/Food-Assistance) |
| Salvation Army Arlington | 518 S Glebe Road, Arlington | Tue 3-5 p.m. (groceries) | 703-979-3380 | [Arlington County food assistance flyer (Feb 2026)](https://www.arlingtonva.us/Government/Departments/DHS/Food-Assistance) |
| ALIVE! Food Hub West End | 510-F South Van Dorn St, Alexandria | Tue-Thu 11 a.m.-6 p.m. (closed 2-3), Sat 9 a.m.-3 p.m. | 703-549-3692 | [Alexandria Food Resource Directory (Jan 2026)](https://www.alexandriava.gov/sites/default/files/2026-01/Alexandria%20Food%20Resource%20Directory.pdf) |
| ALIVE! Food Hub Del Ray | 2601 Mt Vernon Ave, Alexandria | Tue-Thu 12-6 p.m. (closed 2-3), Sat 9 a.m.-3 p.m. | 703-549-3692 | [Alexandria Food Resource Directory (Jan 2026)](https://www.alexandriava.gov/sites/default/files/2026-01/Alexandria%20Food%20Resource%20Directory.pdf) |
| Historic Christ Church Lazarus Food Pantry | 118 N Washington St, Alexandria | Thu 9-10 a.m. | 703-549-1450 ext. 2 | [Alexandria Food Resource Directory (Jan 2026)](https://www.alexandriava.gov/sites/default/files/2026-01/Alexandria%20Food%20Resource%20Directory.pdf) |
| Alexandria Food Pantry (Catholic Charities) | 4725A Eisenhower Ave, Alexandria | Wed-Thu 9 a.m.-1 p.m. (registered clients), Fri 9 a.m.-12 p.m. (new clients) | 703-548-4227 | [Alexandria Food Resource Directory (Jan 2026)](https://www.alexandriava.gov/sites/default/files/2026-01/Alexandria%20Food%20Resource%20Directory.pdf) |
| Grace Episcopal Church Food Pantry | 3601 Russell Rd, Alexandria | Tue and Fri 6-7:30 p.m. | 703-549-1980 | [Alexandria Food Resource Directory (Jan 2026)](https://www.alexandriava.gov/sites/default/files/2026-01/Alexandria%20Food%20Resource%20Directory.pdf) |

The Cardinal Cupboard's semester hours come from a third-party listing because the university page showed only "Closed for the Summer" when checked. Confirm them with Campus Ministry. Pantries that open only on certain weeks of the month (for example, some parish pantries in Brookland) are left out because the directory stores weekly hours. Pantries that work by appointment only, or whose listings had no phone number, are also left out, because every sheet needs a number to call. Shepherd's Table in Silver Spring serves meals rather than groceries, so it is not in the directory. Food for Others' evening neighborhood sites in Fairfax County list only a start time and no site phone, so they are left out rather than guessing an end time. The automated tests use a separate made-up directory ([tests/sample_directory.json](tests/sample_directory.json)), so they don't depend on real listings.

### Cloud resources

| Resource | What it provides | Reachable by |
|---|---|---|
| **EC2 `t3.micro`: web app** (FastAPI, Uvicorn, Nginx) | Sign-in, the referral form, saved sheets, and the admin page for accounts | The volunteer's browser. **The only public endpoint.** |
| **Amazon RDS PostgreSQL `db.t4g.micro`** | One shared pantry directory, accounts with hashed passwords and roles, sessions, and saved sheets tied to their owners | The app only (*Publicly accessible: No*) |
| **EC2 `m7i-flex.large`: vLLM** (CPU, Qwen2.5-0.5B-Instruct) | A private open-weight model behind an OpenAI-compatible endpoint, which writes the sheet | The app only, over the VPC's private network |

All three use AWS free-tier resources. The model server needs 8 GiB of memory, because a 1 GiB `micro` instance cannot hold vLLM and the model.

**What the user would lose without these resources:**

- **One directory everyone shares (RDS).** A spreadsheet on each laptop drifts out of date, and a changed hour has to be fixed in every copy. Saved sheets would also disappear when the program closes.
- **A private model (vLLM on EC2).** Requests reveal where a person in need can go and when. A public chatbot takes that data outside the desk's control, and a desk laptop does not have the memory to serve a model for several volunteers.
- **Central account control (the web app with the database).** An admin creates and deletes volunteer accounts in one place. After a delete, the volunteer's open session and any new login both stop working at once. A local script can't enforce that.

---

## Design details

### Request flow for sign-in

- There is no public registration page and no email address. The first administrator is created by a one-time command on the application host (`python -m pantry.cli create-admin`, see [Set up the initial admin](#5-set-up-the-initial-admin-one-time)). It prompts for a username and password, and if an admin already exists it reports that and exits.
- Only a signed-in admin can create or delete regular accounts. The server checks the admin role on every such request. A regular user's attempt gets **HTTP 403**, and no row is written.
- Account creation trims the username, rejects empty fields, requires the password to be typed twice and match, and enforces a unique username without revealing the existing record. Passwords are hashed with Argon2. Raw passwords are never stored or logged.
- Sign-in checks the password against the stored hash. Failure does not reveal whether the username or the password was wrong. Success creates a session row in the database and a cookie holding only a random session id.
- Logout deletes the session row. Every protected request loads the session and its user from the database. Deleting an account cascades to its sessions, drafts, and sheets, so the old session is rejected at once and a new login fails.

### Request flow for a referral

1. The browser requests the referral page. Without a valid session, the app redirects to sign-in. With one, it loads only that volunteer's saved sheets.
2. The volunteer submits a neighborhood and a pickup window. The app checks the session again and filters the directory with a SQL query.
3. The app sends only the kept rows to vLLM over the VPC's private network, one concurrent request per pantry. The app writes the count line, numbering, and date line itself.
4. The app stores the response as a **draft** with the volunteer's id and the kept row ids, and shows it beside those rows.
5. **Save** marks the draft as saved. **Discard** deletes it. Only saved sheets appear in the list, including after a restart.
6. When a sheet is requested by id, the server checks that its owner matches the session user and returns 404 otherwise.

### Features

| For | Feature |
|---|---|
| Everyone | Sign in with a username and password; log out from any page; **change your own password** (current password required, 8+ characters; other signed-in browsers are signed out); **edit your own details** (full name, optional contact). All of this is on one **Settings** page in the main navigation, which also lists your **signed-in devices** (browser and system, this device marked) with **Sign out all other devices** |
| Volunteers | **Dashboard** with saved-sheet count and recent sheets · **New referral** with progress indicator · draft sheet beside the directory rows with **automatic checks** · **Save / Discard** · **Saved sheets** with search, neighborhood filter, delete · **Print** a clean sheet to hand over · read-only **Directory** |
| Administrator | Own **dashboard**: volunteer count, volunteers signed in now, sheets saved by volunteers (counts only, never content), an **Admin tasks** list with a button for each task, and **Team at a glance** (name, sheets, last sign-in). **Accounts** page: create volunteers with a **full name** (required), username, and **optional contact phone or email** (checked for format, visible only to the admin and the account owner); **edit** a volunteer's details; edit and password reset open in a centered dialog (bottom sheet on phones) with a strong-password **Generate** button and **Show**; **reset a volunteer's password** (signs them out everywhere), delete volunteers (their sheets and sessions go too), see each account's saved sheets and last sign-in. Every admin action is enforced on the server with `require_admin` |
| Everyone | **Help assistant**: a round *Need help?* button on every page opens a chat panel (bottom sheet on phones) with suggested questions for your role. Common how-to questions (write, save, print, find a sheet, change password, sign out devices, and for the admin: add, edit, reset, remove volunteers) are answered instantly from a built-in **help guide**, so the answer is always correct. Any other question goes to the private vLLM model with a role-aware guide, and the answer is labelled *AI answer · may be wrong*. Also a full-page view at `/chat`, opened from the arrow in the chat panel. Requires a signed-in session; the browser never sees the model endpoint or key. Each user's conversation is **saved to their account** (only they can see it), reloads when they come back, and can be removed with **Clear history**; deleting a user deletes it |

**Responsive layout.** One stylesheet, no framework. Page width, spacing, and text size scale with the screen (CSS `clamp()`), up to a 1440 px page on large monitors. Below 1080 px the navigation shows icons only and side panels move under the main content. Below 760 px it becomes a tab bar with short labels, forms become one column, and tables turn into labelled cards so nothing scrolls sideways. Checked at 1920, 1440, 1024, 820, and 390 px wide.

**Design.** The colors are the Catholic University of America palette from [brand.catholic.edu/color](https://brand.catholic.edu/color/): Catholic Blue (#0a3255) and Bright Blue (#2459a9) for the menu bar, page banners, and buttons, and Catholic Red (#b21f2c) for the top edge, the active menu item, the app mark, and the help button. A white top bar (app name, your name, settings, log out) sits over the blue menu bar; each page title sits on a blue banner; dashboard tiles carry a colored top band. The app uses its own name and leaf mark, not the university's logo.

**Help assistant, how it works.** It follows the course's chat request flow (in `pantry/chat.py`). `GET /chat` checks the session cookie, redirects to login without a valid session, and loads that user's saved history from the `chat_messages` table. `POST /chat` (body: one message, at most 1,000 characters) checks the session again, **stores the user's message**, answers it, **stores the response**, and returns the updated conversation. The browser sends only the new message; the server builds the model's context from the user's own last 12 saved messages and adds its own system prompt with the how-to guide for the user's role. Every query filters by the signed-in user's id. `POST /chat/clear` deletes the user's conversation. The model call uses `max_tokens=160`, a repetition penalty, and a cleanup step (drops repeated lines, keeps at most 5 points), because Qwen2.5-0.5B tends to loop. Each model call is logged as `vllm_chat model=... latency_ms=... prompt_tokens=... completion_tokens=...`; guide answers are logged as `chat_guide topic=...`. On a model error the user sees a generic message (502); no address or key is shown. Measured on the deployment's model through the app: a free question took 13–16 s (CPU vLLM); guide answers are instant.

### Sessions and inactivity timeout

A session ends at whichever comes first: **30 minutes without activity** (`SESSION_IDLE_MINUTES`), **8 hours after sign-in** (`SESSION_HOURS`), Log out, a password change or reset, or account deletion. Each request with the session cookie refreshes `sessions.last_seen_at` (written at most once a minute); a request after the idle limit is refused and the session row is **revoked**, so it cannot come back. Two minutes before the limit, the page shows *Still there?* with a countdown and a **Stay signed in** button (`POST /session/ping`). When the countdown ends, the page calls `POST /session/end`, which revokes the session on the server, and then shows the login page with *You were signed out after 30 minutes without activity.* Checking the time left (`GET /session/status`) does not count as activity, so an open but unused tab still times out, while activity in another tab keeps the shared session alive. Tested in a browser with a 3-minute limit: the warning appeared after 60 s, Stay signed in worked, and the page reached the login screen 179 s after the last activity; opening the dashboard afterwards went to login.

### Course request flows: how this app maps to them

| Lecture flow step | This app |
|---|---|
| New user visits a registration page and enters an email and password | **Deliberately not implemented.** The final-project requirements say "no email or self-registration step": the administrator creates accounts (Accounts page), and the one admin is created with `python -m pantry.cli create-admin`. Both validate the input (username without spaces, password of 8+ characters entered twice). |
| Normalize the email (trim, lowercase) | Usernames are trimmed and **lowercased** when created and when signing in, so `Vol1` and `vol1` are one account. Each username belongs to one person only: the admin sees *"The username 'x' is already taken"*, and the database enforces it with a unique constraint plus a unique index on `lower(username)`. |
| Hash the password; store the hash, not the raw password | Argon2 (`argon2-cffi`); only `users.password_hash` is stored. |
| Returning user signs in; verify against the stored hash | `POST /login` looks up the lowercased username and verifies with Argon2. |
| On success, create a session and redirect | A random session token is set as an HttpOnly cookie; only its SHA-256 hash is stored in `sessions`. The redirect goes to the Dashboard, which links to the Assistant. |
| On failure, do not reveal whether the user name or password was wrong | Always "Invalid username or password.", with the same hashing work for unknown users (dummy hash). |
| Browser requests the chat page; check the session cookie; no valid session → login | `GET /chat` uses `get_current_user`; without a valid, unexpired, unrevoked session it redirects to `/login`. |
| Valid session → load that user's chat history | `chat_messages` rows where `owner_id` is the signed-in user, oldest first. |
| On a prompt: check the session again, store the message | `POST /chat` depends on `get_current_user` again, then inserts the user's row. |
| Send the prompt to vLLM on the separate model server over the VPC private network | The app host calls `http://<vLLM private IP>:8000/v1` (security group allows only the app host). Common how-to questions are answered from the built-in help guide instead. |
| Store the model response; return the updated conversation | The assistant row is inserted (with model name and latency), and the response contains the whole conversation. |

### Scope

The directory is seed data. The prototype does not scrape pantry websites, send email or texts, draw maps, or accept public registration. **The model does not choose which rows match.** The database filter does that, and the model only rewrites each kept row in plain language.

### Interface

Screenshots of the current design are in [docs/screenshots/ui/](docs/screenshots/ui/). They come from a local run of this same code on a throwaway SQLite database loaded with the real DMV pantry directory. The sheet in screenshot 04 (Northwest DC, Monday) is real output from the private vLLM server on AWS, reached through an SSH tunnel. The AWS deployment checks below have their own screenshots in [docs/screenshots/first-run/](docs/screenshots/first-run/): browser captures from the live server during the first run on the morning of December 11, 2026, so they show the original design and the made-up sample pantries used at that time.

| Volunteer: generated draft with automatic checks | Administrator: accounts |
|---|---|
| ![Draft sheet](docs/screenshots/ui/ui-04-generated-sheet-with-checks.png) | ![Accounts](docs/screenshots/ui/ui-02-admin-manage-volunteers.png) |

| # | Screen |
|---|---|
| 01 | [Sign-in page](docs/screenshots/ui/ui-01-sign-in.png) |
| 02, 02b | [Accounts: create a volunteer](docs/screenshots/ui/ui-02-admin-manage-volunteers.png), [reset a volunteer's password, with Generate and Show](docs/screenshots/ui/ui-02b-admin-reset-password.png) |
| 03 | [New referral form](docs/screenshots/ui/ui-03-volunteer-new-referral-form.png) |
| 04, 05 | [Draft sheet with checks](docs/screenshots/ui/ui-04-generated-sheet-with-checks.png), [after Save](docs/screenshots/ui/ui-05-sheet-saved.png) |
| 06 | [Saved sheets list with search](docs/screenshots/ui/ui-06-my-saved-sheets.png) |
| 07, 07b | [Volunteer dashboard](docs/screenshots/ui/ui-07-volunteer-dashboard.png), [admin dashboard with tasks and team](docs/screenshots/ui/ui-07b-admin-dashboard.png), [on a phone](docs/screenshots/ui/ui-25-admin-dashboard-phone.png) |
| 08 | [Pantry directory](docs/screenshots/ui/ui-08-pantry-directory.png) |
| 09 | [Volunteer changes their own password](docs/screenshots/ui/ui-09-volunteer-changed-password.png) |
| 10 | [Volunteer opens the admin page: 403](docs/screenshots/ui/ui-10-volunteer-blocked-from-admin-403.png) |
| 11, 16, 17 | Phone (390 px): [dashboard](docs/screenshots/ui/ui-11-mobile-dashboard.png), [accounts as stacked cards](docs/screenshots/ui/ui-16-phone-accounts-stacked.png), [saved sheet](docs/screenshots/ui/ui-17-phone-saved-sheet.png) |
| 20, 21 | [Edit dialog on a phone (bottom sheet)](docs/screenshots/ui/ui-20-phone-edit-dialog.png), [dialog reopens with the error and keeps what was typed](docs/screenshots/ui/ui-21-dialog-keeps-input-on-error.png) |
| 22, 23, 24 | Settings: [volunteer on desktop](docs/screenshots/ui/ui-22-settings-volunteer.png), [admin on tablet, with Administration shortcuts](docs/screenshots/ui/ui-23-settings-admin-tablet.png), [phone](docs/screenshots/ui/ui-24-settings-phone.png) |
| 26, 27 | Help assistant: [desktop, guide answer and AI answer](docs/screenshots/ui/ui-26-help-assistant-desktop.png), [phone with suggested questions](docs/screenshots/ui/ui-27-help-assistant-phone.png) |
| 30, 31 | [Inactivity warning with Stay signed in](docs/screenshots/ui/ui-30-inactivity-warning.png), [login page after the timeout (test run with a 3-minute limit)](docs/screenshots/ui/ui-31-signed-out-after-inactivity.png) |
| 28, 29 | [Assistant page with saved history](docs/screenshots/ui/ui-28-assistant-page-saved-history.png), [on a phone](docs/screenshots/ui/ui-29-assistant-page-phone.png) |
| 32, 33 | [Phone menu opened from the menu button](docs/screenshots/ui/ui-32-phone-menu-open.png), [Settings, Password tab](docs/screenshots/ui/ui-33-settings-password-tab.png) |
| 18, 19 | [Tablet (820 px) saved sheet](docs/screenshots/ui/ui-18-tablet-saved-sheet.png), [large desktop (1920 px) dashboard](docs/screenshots/ui/ui-19-large-desktop-dashboard.png) |
| 12 | [No pantry open in the window: no model request is sent](docs/screenshots/ui/ui-12-no-pantry-open-message.png) |
| 13, 14 | [New volunteer form with name and contact](docs/screenshots/ui/ui-13-new-volunteer-form-filled.png), [admin edits a volunteer's details](docs/screenshots/ui/ui-14-admin-edit-volunteer-details.png) |
| 09b, 15 | [Volunteer's own details and password](docs/screenshots/ui/ui-09b-volunteer-account-details.png), [admin prompted to add their name](docs/screenshots/ui/ui-15-admin-account-add-your-name.png) |

---

## Architecture

```
                        Internet (browser: desktop or phone)
                            │  HTTP :80   ← the ONLY endpoint a user can reach
                            ▼
 ┌──────────────────────────────── AWS VPC (us-east-1) ──────────────────────────────────┐
 │                                                                                       │
 │  EC2 t3.micro ─ "app host" (public IP, SG: 80 from anywhere, 22 from my IP)           │
 │  ┌─────────────────────────────────────────────────────────────────────────────────┐  │
 │  │ Nginx :80 ──► Uvicorn 127.0.0.1:8000 (2 workers, systemd "pantry") ──► FastAPI  │  │
 │  │   Pages a user can open (all need a session cookie except /login):              │  │
 │  │   • /login, /logout                    • /dashboard, /directory                 │  │
 │  │   • /referrals  (POST writes a sheet)  • /sheets, /sheets/{id}[/save|/discard]  │  │
 │  │   • /account (Settings: profile, password, devices)                             │  │
 │  │   • /chat, /chat/history, /chat/clear  (help assistant)                         │  │
 │  │   • /session/status, /session/ping, /session/end  (inactivity timeout)          │  │
 │  │   • /admin/users[...]  (admin only; everyone else gets 403)                     │  │
 │  │   On the host only, not on the web:  python -m pantry.cli create-admin          │  │
 │  └───────────────┬──────────────────────────────────────┬──────────────────────────┘  │
 │                  │ SQL :5432, private IP                │ POST /v1/chat/completions   │
 │                  │                                      │ :8000, private IP, API key  │
 │                  ▼                                      ▼                             │
 │  RDS PostgreSQL db.t4g.micro                  EC2 m7i-flex.large ─ "model host"       │
 │  Publicly accessible: No                      Docker: vLLM (CPU) serving              │
 │  SG: 5432 from the app SG only                Qwen/Qwen2.5-0.5B-Instruct              │
 │  tables: users, sessions, pantries,           SG: 8000 and 22 from the app SG only;   │
 │  sheets, chat_messages                        no inbound rule from the internet       │
 └───────────────────────────────────────────────────────────────────────────────────────┘
```

**Who can reach what.** From the internet, only port 80 on the app host. The database and the model server have private addresses only, and their security groups accept traffic from the app host alone. The browser never sees the model's address or key: every model call is made by the app on the server.

**One referral request, end to end:**

1. The browser sends `POST /referrals` with the session cookie to Nginx on the app host, which passes it to FastAPI.
2. FastAPI hashes the cookie token and looks up the session and user in **RDS** (`get_current_user`). Without a valid, unexpired, recently active session it returns 401 (pages redirect to `/login`).
3. A SQL filter over `pantries` in **RDS** keeps only the rows in that area that are open in that time window. The model never chooses pantries.
4. Each kept row goes to **vLLM** at `http://<VLLM_PRIVATE_IP>:8000/v1/chat/completions`, one request per pantry, sent at the same time. The app checks each paragraph and asks once more if one dropped the name, address, phone, or opening time. The request is timed and logged (`vllm_request ... latency_ms=...`).
5. The draft is stored in `sheets` in **RDS** with `owner_id`. The page shows the draft, the kept rows, and the automatic checks.
6. **Save** sets `status = 'saved'`; **Discard** deletes the draft. Every sheet route checks that the signed-in user owns the sheet.

**One help-assistant message:** `POST /chat` checks the session in **RDS**, stores the message in `chat_messages`, answers from the built-in help guide or sends the user's last 12 messages to **vLLM**, stores the reply, and returns the conversation.

## Code layout

| Path | What it does |
|---|---|
| `pantry/main.py` | FastAPI app, error handling for 401/403, router wiring |
| `pantry/auth.py` | Server-side sessions (`get_current_user`, `require_admin`) |
| `pantry/routes_auth.py` | `/login`, `/logout`, `/account` (change own password) |
| `pantry/routes_pages.py` | `/dashboard`, `/directory` |
| `pantry/routes_admin.py` | Admin-only account creation, deletion, and password reset |
| `pantry/routes_referrals.py` | Referral form, drafts, save/discard, saved-sheet list with search, delete, owner-checked sheets |
| `pantry/directory.py` | SQL filter over the pantry directory |
| `pantry/llm.py` | vLLM client, prompt, timing log, draft checks |
| `pantry/chat.py` | Help assistant: `/chat` route, built-in help guide, role-aware system prompt, reply cleanup |
| `pantry/models.py` | Tables: `users`, `sessions`, `pantries`, `sheets` |
| `pantry/cli.py` | `init-db`, `seed-directory`, `create-admin` |
| `pantry/seed_directory.json` | Pantry directory: real DC, Maryland, and Virginia pantries near CUA, checked Dec 11, 2026 (see [Directory data](#directory-data)) |
| `tests/test_verification.py` | Tests that mirror the assignment's verification steps |
| `tests/test_features.py` | Tests for password change and reset, password rules, search, delete, dashboard, directory, error pages |
| `pantry/templates/`, `pantry/static/style.css` | Server-rendered pages and one stylesheet (no external fonts, CDNs, or frameworks) |
| `deploy/` | systemd unit, Nginx config, app-host setup script, vLLM launch script |
| `scripts/load_test.py` | Concurrent-request test for the throughput question |

## Run locally (no AWS needed)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # SQLite by default
python -m pantry.cli init-db
python -m pantry.cli seed-directory
python -m pantry.cli create-admin
uvicorn pantry.main:app --reload     # open http://127.0.0.1:8000
python -m pytest -q                  # 90 tests, uses a fake model
```

Generating a sheet locally needs a reachable vLLM server in `VLLM_BASE_URL`. Everything else works without one.

---

## Deployment

### Required settings (`.env` on the app host, never committed)

```bash
DATABASE_URL=postgresql+psycopg://<DB_USER>:<DB_PASSWORD>@<RDS_ENDPOINT>:5432/<DB_NAME>
VLLM_BASE_URL=http://<VLLM_PRIVATE_IP>:8000/v1
VLLM_API_KEY=<VLLM_API_KEY>
VLLM_MODEL=Qwen/Qwen2.5-0.5B-Instruct
SESSION_HOURS=8
SESSION_IDLE_MINUTES=30
COOKIE_SECURE=false        # true only if you add HTTPS
```

`.env.example` has these placeholders. `.env` is in `.gitignore`.

### 1. Network and security groups

1. Use the default VPC.
2. Create three security groups:
   - `pantry-app-sg`: inbound 80 from `0.0.0.0/0`, and 22 from `<YOUR_IP>/32`.
   - `pantry-db-sg`: inbound 5432 from `pantry-app-sg` only.
   - `pantry-vllm-sg`: inbound 8000 and 22 from `pantry-app-sg` only. No internet-facing inbound rule.

### 2. Database (RDS)

1. Create an RDS PostgreSQL instance from the free-tier template: `db.t4g.micro`, **Publicly accessible: No**, security group `pantry-db-sg`, initial database name `<DB_NAME>`.
2. Copy the endpoint into `DATABASE_URL`.

### 3. Model server (vLLM)

1. Launch an EC2 `m7i-flex.large` with Ubuntu 24.04, security group `pantry-vllm-sg`, and a 25 GiB disk (the CPU image is 7.9 GB). First check that this type is free-tier eligible in your console.
2. SSH in through the app host: `ssh -J ubuntu@<APP_PUBLIC_IP> ubuntu@<VLLM_PRIVATE_IP>`.
3. Install Docker, copy `deploy/vllm/run_vllm.sh` to the host, and run:

   ```bash
   export VLLM_API_KEY=<VLLM_API_KEY>
   ./run_vllm.sh                # uses vllm/vllm-openai-cpu:latest-x86_64
   docker logs -f vllm          # wait for "Application startup complete" (~150 s)
   ```

4. From the app host, confirm private access works: `curl -H "Authorization: Bearer <VLLM_API_KEY>" http://<VLLM_PRIVATE_IP>:8000/v1/models`.
5. From your laptop, confirm there is no public access: `curl --max-time 5 http://<VLLM_PUBLIC_IP>:8000/v1/models` must time out.

### 4. Application

1. Launch an EC2 `t3.micro` with Ubuntu 24.04 and security group `pantry-app-sg`.
2. On the host:

   ```bash
   git clone https://github.com/Ruhorimberedieudonne2020/food-pantry-referral.git
   cd food-pantry-referral
   bash deploy/app/setup_app_host.sh   # first run creates .env and stops
   nano .env                           # fill in DATABASE_URL, VLLM_BASE_URL, VLLM_API_KEY
   bash deploy/app/setup_app_host.sh   # installs, creates tables, seeds, starts systemd + Nginx
   ```

3. To update a running host: `git pull`, then `.venv/bin/python -m pantry.cli init-db` (it creates missing tables and adds columns introduced later, such as `users.full_name`, `users.contact`, `sessions.device`, and `sessions.last_seen_at`, and new tables such as `chat_messages`, keeping existing rows), then `sudo systemctl restart pantry`. If `pantry/seed_directory.json` changed, also run `.venv/bin/python -m pantry.cli seed-directory` to reload the pantry list (saved sheets keep their text).

### 5. Set up the initial admin (one-time)

On the app host, from the repository directory:

```bash
.venv/bin/python -m pantry.cli create-admin
```

The command prompts for a username and a password, typed twice. It saves the account with the `admin` role and an Argon2 hash. If an admin already exists, it prints `An admin account already exists. Nothing was changed.` and exits with code 1.

### 6. Run the workflow

1. Open `http://<APP_PUBLIC_IP>/` and sign in as the admin. Click **Add volunteer** (on the Dashboard or the Accounts page) and create a volunteer account.
2. In a separate browser session (a private window), sign in as the volunteer. Choose Northwest DC, Monday, 09:00–23:59 and press **Write referral sheet**. Check the draft against the rows and checks shown, then press **Save sheet**.
3. App logs, including the vLLM timing line: `sudo journalctl -u pantry -f`.

### 7. Shut down resources that incur charges

```bash
# Stop (keeps data, no compute charge):
aws ec2 stop-instances --instance-ids <APP_INSTANCE_ID> <VLLM_INSTANCE_ID>
aws rds stop-db-instance --db-instance-identifier <DB_INSTANCE_ID>   # RDS restarts itself after 7 days

# Tear down completely when the project is graded:
aws ec2 terminate-instances --instance-ids <APP_INSTANCE_ID> <VLLM_INSTANCE_ID>
aws rds delete-db-instance --db-instance-identifier <DB_INSTANCE_ID> --skip-final-snapshot
# Then delete leftover EBS volumes, snapshots, Elastic IPs, and the three security groups in the console.
```

Stopping the app host gives it a new public IP when it starts again (no Elastic IP is attached), so use the new address in the browser and in your SSH settings.

---

## Deployment checks

All checks below were run on the deployed system on **December 11, 2026** (app at `http://54.159.31.189`). The first run's screenshots (numbered as in the table) are in [docs/screenshots/first-run/](docs/screenshots/first-run/); they were taken before the redesign and the switch to real pantry data, so they show the original look and the made-up sample pantries. The re-run on the final version further down is documented with server logs and database checks. Raw command output and server log lines are in [docs/deployment-evidence.md](docs/deployment-evidence.md). The local test suite (`python -m pytest -q`, 90 tests) covers the same steps on SQLite and PostgreSQL.

| # | Check | Expected | Result on AWS |
|---|---|---|---|
| 1 | `create-admin` on the app host, then run it again | Admin saved with role `admin` and an Argon2 hash; the second run refuses | ✅ RDS row `admin admin $argon2id$...`. The second-run refusal was verified locally and in the tests (`test_create_admin_command_refuses_second_admin`); *to show on AWS in the video* |
| 2 | Admin signs in and creates `volunteer1` | Account created | ✅ "Created account volunteer1"; RDS: `(2, 'volunteer1', 'user')` |
| 3 | `volunteer1` signs in (separate incognito session), generates and saves a sheet | Sheet saved and owned by volunteer1 | ✅ RDS: `sheet 1 owner_id 2 volunteer1 saved`; all 8 draft checks passed (screenshot 03) |
| 4 | `volunteer1` logs out, then submits again | 401, no model call | ✅ `POST /sheets/3/save` → 401 after `POST /logout` (screenshot 05); `POST /referrals` with no session → 401; volunteer1's sessions marked revoked; no vLLM call after logout |
| 5 | `sudo systemctl restart pantry`, then `volunteer1` signs in again | Saved sheet still listed and opens | ✅ After the restart at 06:51:18 UTC: `POST /login` 303, `GET /sheets/3` 200 (screenshot 06) |
| 6 | Signed in as `volunteer1`: open `/admin/users` and `POST /admin/users` (create "sneaky") | 403 and no new row | ✅ Both 403 (screenshots 07, 08); RDS still only `admin`, `volunteer1`; "sneaky" does not exist |
| 7 | Admin deletes `volunteer1`; the open volunteer session reloads | Redirected to sign-in | ✅ `POST /admin/users/2/delete` 303 (screenshot 09); RDS: volunteer1's sheets and sessions deleted; reload → `GET /referrals` 303 to `/login` |
| 8 | Fresh login with the deleted credentials | Fails | ✅ `POST /login` → 401, "Invalid username or password." (screenshot 10) |
| 9 | From the internet: vLLM port 8000 and 22, RDS port 5432 | No connection | ✅ All three: no connection. From the app host: vLLM 200 with API key, 401 without |

**Re-run on the final version (December 11, 2026, 18:19–21:17 UTC).** After the redesign, Settings page, help assistant, inactivity timeout and unique-username changes, the same steps were run again on AWS with a new account `verify1`. Every check passed again:

| # | Check | Result on AWS (server log / RDS) |
|---|---|---|
| 1 | Admin creates `verify1` | ✅ RDS: `(6, 'verify1', 'user')`, Argon2 hash |
| 2 | `verify1` generates and saves a sheet | ✅ `vllm_request ... rows=2 calls=2 latency_ms=11239`; sheet #5 saved, owner 6 |
| 3 | `verify1` logs out, then submits again | ✅ Session revoked; `GET /referrals` 303 to sign-in; `POST /referrals` and `POST /chat` with no session → 401 |
| 4 | `sudo systemctl restart pantry`, sign in again | ✅ Restarted twice (18:28:02, 18:35:00); `GET /sheets/5` 200, sheet still there |
| 5 | `verify1` opens `/admin/users` and sends `POST /admin/users` ("sneaky") | ✅ Both 403; RDS: no "sneaky" account |
| 6 | Admin deletes `verify1` while its sheet tab is open | ✅ `POST /admin/users/6/delete` 303; RDS: user, sheet #5, sessions and chat messages all 0 rows |
| 7 | Reload the open sheet tab, then log in with the deleted credentials | ✅ `GET /sheets/5` 303 to `/login`; `POST /login` 401, "Invalid username or password." |

Log lines for the re-run are in [docs/deployment-evidence.md](docs/deployment-evidence.md#re-run-on-the-final-version).

## Operational measurement

One traced request from the app to vLLM: Hope Street, Tuesday 17:00–23:59, which keeps 2 pantries (measured with the earlier made-up directory; the code path is the same). The app logs this line for every sheet (`sudo journalctl -u pantry`):

```
INFO pantry.llm vllm_request model=Qwen/Qwen2.5-0.5B-Instruct rows=2 calls=2 latency_ms=11702 prompt_tokens=751 completion_tokens=122
```

| Field | Value |
|---|---|
| Model | `Qwen/Qwen2.5-0.5B-Instruct`, vLLM CPU image, `m7i-flex.large` (2 vCPU, AVX-512/AMX) |
| What was timed | Wall-clock time from the app sending the first request to vLLM until the last full response arrived (`time.perf_counter()` around the concurrent, non-streaming `chat.completions.create` calls in `pantry/llm.py`). It excludes the browser and database. |
| Elapsed time | **11.7 s** for the 2-pantry sheet (2 concurrent calls); 9.9 s for a 1-pantry sheet |
| Tokens | 751 prompt + 122 completion |
| For comparison | The database steps of a request (session/user lookup plus directory filter) take **1.7 ms** (median of 20) |

**Re-measured with the real DMV directory** (December 11, 2026, on the app host against the deployed vLLM and RDS):

```
vllm_request model=Qwen/Qwen2.5-0.5B-Instruct rows=2 calls=2 latency_ms=14266 prompt_tokens=832 completion_tokens=160
vllm_request model=Qwen/Qwen2.5-0.5B-Instruct rows=5 calls=5 latency_ms=22262 prompt_tokens=2165 completion_tokens=484
```

| Sheet | Pantries (vLLM calls) | Elapsed | Tokens | Failed checks |
|---|---|---|---|---|
| Northwest DC, Monday | 2 | **14.3 s** | 832 + 160 | 0 |
| Arlington, VA, Wednesday | 5 | **22.3 s** | 2,165 + 484 | 0 |

The directory filter in RDS took **1.4 ms** (median of 5). Real entries are longer than the made-up ones (full addresses, eligibility notes), so each sheet takes a few seconds more, but five pantries sent at the same time take well under five times as long as one, because vLLM batches the concurrent calls.

**Measured revision:** the first deployed version sent one prompt for the whole sheet. On the same hardware it took **27.3 s** (361 + 160 tokens). It sometimes invented entries, and once ran to the 400-token limit (68 s). The current version has the app write the header, numbering, and date line, and asks the model for one paragraph per pantry, sent concurrently. It took 11.7 s and passed all checks in every test run. Details are in [docs/deployment-evidence.md](docs/deployment-evidence.md).

## Design decision: what limits throughput at 20× load

**The CPU-only vLLM server limits throughput first.** Measured on the deployed system with the earlier made-up directory: Hope Street sheets (2 vLLM calls each) sent at the same time from the app host, using the app's own `generate_sheet` code:

| Sheets at once | vLLM calls | Median time per sheet | Sheets per minute | Completion tokens/s | Draft checks passed |
|---|---|---|---|---|---|
| 1 | 2 | 11.7 s | 5.1 | 10.4 | 1/1 |
| 5 | 10 | 14.7 s | 20.4 | 41.4 | 5/5 |
| 20 | 40 | 23.1 s | 51.4 | 104.5 | 20/20 |

- **Evidence:** during the 20× run, the vLLM container used **204% CPU** (both vCPUs saturated) and 6.2 of 7.6 GiB of memory. The database steps take 1.7 ms per request, more than 6,000 times less than generation, and the app host only waits on network calls.
- **Why 20× still works:** vLLM batches concurrent requests, so 20× the load raised throughput 10× (5.1 → 51.4 sheets per minute) while latency only doubled (11.7 → 23.1 s). This is why the app sends one request per pantry concurrently instead of one long request.
- **What breaks next:** with both cores saturated, more load mostly adds latency. Its KV cache (174,720 tokens) is not the limit at this size. The next limits are the app's request threads (2 Uvicorn workers, each request holding a thread for the full generation) and the 180 s Nginx timeout.
- **How to scale:** the app tier is stateless, since sessions and sheets live in RDS. It could run as an Auto Scaling group behind an Application Load Balancer, as in lecture 14. Real headroom, though, needs a larger CPU or GPU instance for vLLM, or several vLLM servers behind a load balancer.

---

## Future work

The prototype keeps the two roles the assignment asks for: one administrator, created once on the server with `create-admin`, and volunteers, whom only the administrator can add. A real campus desk would likely need three more roles, each limited to its own job and checked on the server like the admin role is today:

- **Directory editor** (most needed). Pantry hours, phone numbers, and notes change often. Today they are updated by editing [pantry/seed_directory.json](pantry/seed_directory.json) and running `python -m pantry.cli seed-directory` on the server. A directory editor could update a pantry inside the app, with each change recorded and the "last checked" date set automatically.
- **Shift lead or coordinator.** Adds volunteers and resets their passwords during a shift, but cannot change the administrator account. The desk would no longer depend on one person when a volunteer forgets a password.
- **Read-only viewer.** Sees the dashboard counts and the team list but changes nothing. Useful for a supervisor or someone reviewing the program.

Other steps for real use: store monthly schedules (for example, "third Saturday"), so the many pantries that open once or twice a month can be included; confirm each pantry's hours with the pantry every semester; and put the app behind HTTPS with a domain name before anyone outside the class uses it.

## AI use disclosure

- **Claude (Anthropic) via Claude Code** checked the proposal against the assignment requirements. It found a contradiction in the save step, unclear free-tier sizing, an unnamed database, and a thin model role. It then revised the proposal PDF and drafted this README, including the architecture sketch and deployment outline.
- **Claude Code also wrote the first version of the application code**, working from the assignment and the course lecture on authenticated LLM services. That includes the FastAPI app, server-side sessions, admin-only account management, the directory filter, the vLLM client and draft checks, the test suite, and the deployment files. It ran the tests locally and committed each stage separately. I reviewed the code and am responsible for deploying and testing it on AWS.
- **Claude Code also ran the AWS deployment** from my machine, after I signed the AWS CLI in and approved each step. It created the security groups, RDS, and both EC2 instances, set up the servers over SSH, and ran the private-endpoint checks, the latency measurement, and the load test. It also found and fixed the deployment bugs recorded in the commit history (the vLLM launch script, and the prompt redesign after testing the real model). I created the admin account myself, so its password was never shared, and I did the browser checks shown in the deployment screenshots. Claude Code took the interface screenshots in [docs/screenshots/ui/](docs/screenshots/ui/) with headless Chrome against a local copy, and fixed two layout bugs they revealed on the Accounts page.
