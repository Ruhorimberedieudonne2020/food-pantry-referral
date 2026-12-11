# Food Pantry Referral Guide

**CSC/DA/AI 410/510 · Cloud Computing · Fall 2026 Final Project**
Student: Dieudonne Ruhorimbere

A volunteer turns a neighborhood and a pickup time into a checked referral sheet, written by an open-weight model served privately with vLLM on AWS.

> **Status:** proposal stage. The code, deployment checks, and measurement sections below are filled in as the prototype is built. Commands show the planned interface and are updated to match the code as it lands.

---

## Proposal

*(Full version, with the request flows written out: [Food_Pantry_Referral_Proposal.pdf](Food_Pantry_Referral_Proposal.pdf).)*

### The user and the problem

**User:** a volunteer at a campus food-security desk.

**Task:** someone who needs groceries gives the volunteer a neighborhood and a time they can pick up food. The volunteer has to hand them a short referral sheet: which pantry is open then, its address and phone number, what to bring, and how to get in.

**Why it is hard today:** the pantry directory is a spreadsheet, and the volunteer has to use it while the person waits. Hours vary by day and time, so a pantry in the right neighborhood can still be closed. Matching rows have to be rewritten into plain language by hand, which makes it easy to copy a wrong phone number or the wrong pantry. The finished sheet is lost when the shift ends, so the next call starts from scratch.

### One example

1. **The volunteer enters** neighborhood `Hope Street` and pickup window `Tuesday after 5:00 p.m.`
2. **The app filters the directory** in the database. Only pantries in that neighborhood whose hours overlap the window are kept:

   | Pantry | Neighborhood | Hours | Phone | Result |
   |---|---|---|---|---|
   | Hope Street Cupboard | Hope Street | Tue 5:30-7:30 p.m. | 555-0142 | **Kept** |
   | Grace Hall Pantry | Hope Street | Tue 6:00-8:00 p.m. | 555-0163 | **Kept** |
   | Hope Street Morning Table | Hope Street | Tue 9:00-11:00 a.m. | 555-0151 | Dropped: closed by 5 p.m. |
   | River Market Pantry | Hope Street | Wed 10 a.m.-1 p.m. | 555-0177 | Dropped: wrong day |
   | West End Food Shelf | West End | Tue 4:00-6:00 p.m. | 555-0190 | Dropped: wrong area |

   *(Seed data for the prototype, last verified Nov 18, 2026. Not a live directory.)*

3. **The model writes the sheet.** Only the two kept rows go to the private vLLM server. The model merges them into one plain-language sheet, lists the pantry that opens first at the top, and uses only fields from those rows:

   > **Two pantries near Hope Street are open on Tuesday evening.**
   > 1. **Hope Street Cupboard** (opens first). Tuesday 5:30-7:30 p.m. at 120 Hope Street. Phone 555-0142. Bring a photo ID. Use the side door and ask for the cupboard line.
   > 2. **Grace Hall Pantry.** Tuesday 6:00-8:00 p.m. at 48 Hope Street, Grace Hall basement. Phone 555-0163. No ID needed. Bring your own bags and enter from the parking lot.
   >
   > Hours last checked November 18, 2026. If you can, call before you go.

4. **The volunteer uses the output to finish the task.** The kept rows stay on screen next to the draft, and the volunteer checks each address, time, and phone number against them. If anything doesn't match, they press **Discard**. If it all matches, they press **Save** and hand the sheet to the person. The saved sheet is still on their account after they log out and after the app restarts, so the next call does not start from scratch.

### Cloud resources

| Resource | What it provides | Reachable by |
|---|---|---|
| **EC2 `t3.micro`: web app** (Flask, Gunicorn, Nginx) | Sign-in, the referral form, saved sheets, and the admin page for accounts | The volunteer's browser. **The only public endpoint.** |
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

- There is no public registration page and no email address. The first administrator is created by a one-time command on the application host (see [Set up the initial admin](#5-set-up-the-initial-admin-one-time)). It prompts for a username and password, and if an admin already exists it reports that and exits.
- Only a signed-in admin can create or delete regular accounts. The server checks the admin role on every such request. A regular user's attempt gets **HTTP 403**, and no row is written.
- Account creation trims the username, rejects empty fields, requires the password to be typed twice and match, and enforces a unique username without revealing the existing record. Passwords are hashed with Argon2. Raw passwords are never stored or logged.
- Sign-in checks the password against the stored hash. Failure does not reveal whether the username or the password was wrong. Success creates a session row in the database and a cookie holding only a random session id.
- Logout deletes the session row. Every protected request loads the session and its user from the database. Deleting an account cascades to its sessions, drafts, and sheets, so the old session is rejected at once and a new login fails.

### Request flow for a referral

1. The browser requests the referral page. Without a valid session, the app redirects to sign-in. With one, it loads only that volunteer's saved sheets.
2. The volunteer submits a neighborhood and a pickup window. The app checks the session again and filters the directory with a SQL query.
3. The app sends only the kept rows to vLLM over the VPC's private network.
4. The app stores the response as a **draft** with the volunteer's id and the kept row ids, and shows it beside those rows.
5. **Save** marks the draft as saved. **Discard** deletes it. Only saved sheets appear in the list, including after a restart.
6. When a sheet is requested by id, the server checks that its owner matches the session user and returns 404 otherwise.

### Scope

The directory is seed data. The prototype does not scrape pantry websites, send email or texts, draw maps, or accept public registration. **The model does not choose which rows match.** The database filter does that, and the model only orders and phrases the rows the filter kept.

---

## Architecture

```
                         Internet
                            │  HTTPS / HTTP (80, 443)   ← the ONLY endpoint a user can reach
                            ▼
 ┌──────────────────────────── AWS VPC ───────────────────────────────────┐
 │                                                                        │
 │   EC2 t3.micro  ─ "app host"                                           │
 │   ┌─────────────────────────────────────────────┐                      │
 │   │ Nginx → Gunicorn → Flask app (pantry)       │                      │
 │   │  • /login, /logout                          │                      │
 │   │  • /referrals (form, drafts, saved sheets)  │                      │
 │   │  • /admin/users (admin role only)           │                      │
 │   │  • CLI: flask --app pantry create-admin     │                      │
 │   └──────────────┬──────────────────┬───────────┘                      │
 │                  │ SQL (5432)       │ HTTP POST /v1/chat/completions   │
 │                  │ private IP       │ (8000), private IP               │
 │                  ▼                  ▼                                  │
 │   RDS PostgreSQL db.t4g.micro     EC2 m7i-flex.large ─ "model host"    │
 │   Publicly accessible: No         vLLM (CPU) serving                   │
 │   SG: 5432 from app SG only       Qwen/Qwen2.5-0.5B-Instruct           │
 │   tables: users, sessions,        SG: 8000 (and 22) from app SG only   │
 │   pantries, sheets                no inbound rule from the internet    │
 └────────────────────────────────────────────────────────────────────────┘
```

**One referral request, end to end:** browser → Nginx (app host) → Flask checks the session in **RDS** → SQL filter over `pantries` in **RDS** → kept rows sent to **vLLM** at `http://<VLLM_PRIVATE_IP>:8000/v1/chat/completions` → draft stored in `sheets` in **RDS** with `owner_id` → page shows draft + kept rows → **Save** sets `status = 'saved'`.

---

## Deployment

> The steps below are the planned procedure. Exact commands are confirmed and updated as each component is deployed.

### Required settings (`.env` on the app host, never committed)

```bash
DATABASE_URL=postgresql+psycopg://<DB_USER>:<DB_PASSWORD>@<RDS_ENDPOINT>:5432/<DB_NAME>
SECRET_KEY=<RANDOM_64_CHAR_STRING>
VLLM_BASE_URL=http://<VLLM_PRIVATE_IP>:8000/v1
VLLM_MODEL=Qwen/Qwen2.5-0.5B-Instruct
VLLM_API_KEY=<VLLM_API_KEY>
```

A `.env.example` with these placeholders is committed. `.env` is listed in `.gitignore`.

### 1. Network and security groups

1. Use the default VPC (or create one).
2. Create three security groups:
   - `sg-app`: inbound 80/443 from `0.0.0.0/0`, and 22 from `<YOUR_IP>/32`.
   - `sg-db`: inbound 5432 from `sg-app` only.
   - `sg-vllm`: inbound 8000 and 22 from `sg-app` only. No internet-facing inbound rule.

### 2. Database (RDS)

1. Create an RDS PostgreSQL instance on the free-tier template, `db.t4g.micro`, **Publicly accessible: No**, security group `sg-db`.
2. Note the endpoint, then set `DATABASE_URL`.

### 3. Model server (vLLM)

1. Launch an EC2 `m7i-flex.large` (check that it's free-tier eligible in your console) with Ubuntu 24.04, security group `sg-vllm`, and a 30 GiB disk.
2. SSH in through the app host: `ssh -J ubuntu@<APP_PUBLIC_IP> ubuntu@<VLLM_PRIVATE_IP>`.
3. Install Docker and start vLLM's CPU image:

   ```bash
   docker run -d --name vllm --restart unless-stopped -p 8000:8000 \
     -e VLLM_CPU_KVCACHE_SPACE=2 \
     <VLLM_CPU_IMAGE> \
     --model Qwen/Qwen2.5-0.5B-Instruct --max-model-len 2048 \
     --api-key <VLLM_API_KEY>
   ```

4. From the app host, confirm it is reachable privately: `curl -H "Authorization: Bearer <VLLM_API_KEY>" http://<VLLM_PRIVATE_IP>:8000/v1/models`.
5. From your laptop, confirm it is **not** reachable: `curl --max-time 5 http://<VLLM_PUBLIC_IP>:8000/v1/models` should time out.

### 4. Application

1. Launch an EC2 `t3.micro` with Ubuntu 24.04 and security group `sg-app`.
2. Run:

   ```bash
   git clone <REPO_URL> && cd <REPO_DIR>
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env    # then fill in the placeholders
   flask --app pantry init-db      # create tables
   flask --app pantry seed-directory   # load the sample pantry rows
   ```

3. Run the app under Gunicorn as a systemd service behind Nginx (unit file and Nginx config in `deploy/`).

### 5. Set up the initial admin (one-time)

On the app host, from the repository directory with the virtualenv active:

```bash
flask --app pantry create-admin
```

The command prompts for a username and a password (typed twice). If an admin already exists, it prints `An admin account already exists.` and exits without changes.

### 6. Run the workflow

1. Open `http://<APP_PUBLIC_IP>/` and sign in as the admin. Create a regular user under **Admin → Users**.
2. In a separate browser session, sign in as that user. Enter a neighborhood and a pickup window, review the draft against the kept rows, and press **Save**.

### 7. Shut down resources that incur charges

```bash
# Stop (keeps data, no compute charge):
aws ec2 stop-instances --instance-ids <APP_INSTANCE_ID> <VLLM_INSTANCE_ID>
aws rds stop-db-instance --db-instance-identifier <DB_INSTANCE_ID>   # RDS restarts itself after 7 days

# Tear down completely when the project is graded:
aws ec2 terminate-instances --instance-ids <APP_INSTANCE_ID> <VLLM_INSTANCE_ID>
aws rds delete-db-instance --db-instance-identifier <DB_INSTANCE_ID> --skip-final-snapshot
# Then delete leftover EBS volumes, snapshots, and Elastic IPs in the console.
```

---

## Deployment checks

*To be filled in from the deployed system.*

| # | Check | Expected | Result |
|---|---|---|---|
| 1 | Admin signs in and creates regular user `volunteer1` | Account created | TBD |
| 2 | `volunteer1` signs in (separate browser), generates and saves a sheet | Sheet listed | TBD |
| 3 | `volunteer1` logs out, then submits a referral | Redirected to sign-in, no model call | TBD |
| 4 | Restart the app (`sudo systemctl restart pantry`), then `volunteer1` signs in | Saved sheet still listed and opens | TBD |
| 5 | Signed in as `volunteer1`, `POST /admin/users` | HTTP 403, no row in `users` | TBD |
| 6 | `volunteer1` requests another user's sheet id | HTTP 404 | TBD |
| 7 | Admin deletes `volunteer1`; the old `volunteer1` session reloads the sheet | Redirected to sign-in | TBD |
| 8 | Fresh login with the deleted credentials | Login fails | TBD |
| 9 | `curl` to vLLM port 8000 and RDS port 5432 from the internet | Connection times out | TBD |

## Operational measurement

*To be filled in.* One traced request from the app to vLLM:

| Field | Value |
|---|---|
| Model | `Qwen/Qwen2.5-0.5B-Instruct` |
| Instance | `m7i-flex.large`, CPU only |
| Prompt / completion tokens | TBD |
| Elapsed time, from app sending the request to receiving the full response | TBD |
| How it was measured | `time.perf_counter()` around the OpenAI client call in the app, logged per request |

## Design decision: what limits throughput at 20× load

*To be completed with the measurement above.* Expected answer: the CPU-only vLLM server. The web and database steps are short queries, while each sheet needs a full generation pass on two vCPUs. The evidence is the elapsed time per request, compared with the time for 20 concurrent requests.

---

## AI use disclosure

- **Claude (Anthropic) via Claude Code** checked the proposal against the assignment requirements. It found a contradiction in the save step, unclear free-tier sizing, an unnamed database, and a thin model role. It then revised the proposal PDF and drafted this README, including the architecture sketch and deployment outline.
- *(Add further AI use here as the code is written, for example code generation, debugging, and test writing.)*
