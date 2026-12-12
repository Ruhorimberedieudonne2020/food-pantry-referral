# Deployment evidence (AWS us-east-1, December 11, 2026)

Raw results recorded while deploying and testing. Screenshots of the first run are in [screenshots/first-run/](screenshots/first-run/) (original design and sample pantries, taken before the redesign).

## Resources

| Resource | Details |
|---|---|
| App host `pantry-app` | EC2 `t3.micro`, Ubuntu 24.04, public IP 54.159.31.189, private IP 172.31.22.79, security group `pantry-app-sg` |
| Model host `pantry-vllm` | EC2 `m7i-flex.large` (2 vCPU, 7.6 GiB, AVX-512 + AMX), private IP 172.31.24.120, security group `pantry-vllm-sg` |
| Database `pantry-db` | RDS PostgreSQL 18.3, `db.t4g.micro`, 20 GB, `PubliclyAccessible: False`, security group `pantry-db-sg` |
| Model | `Qwen/Qwen2.5-0.5B-Instruct` in `vllm/vllm-openai-cpu:latest-x86_64`, 2 GiB KV cache, ready ~150 s after start |

## Security group inbound rules

```
pantry-app-sg   80/tcp   from 0.0.0.0/0
                22/tcp   from <admin IP>/32
pantry-vllm-sg  8000/tcp from pantry-app-sg only
                22/tcp   from pantry-app-sg only
pantry-db-sg    5432/tcp from pantry-app-sg only
```

## Private endpoints

| Check | Result |
|---|---|
| App host → vLLM `/v1/models` with API key | 200 |
| App host → vLLM `/v1/models` without API key | 401 |
| App host → RDS port 5432 | open |
| Internet (laptop) → vLLM 54.166.84.62:8000 | no connection (timed out) |
| Internet (laptop) → vLLM 54.166.84.62:22 | no connection |
| Internet (laptop) → RDS endpoint port 5432 | no connection |
| Internet (laptop) → app `/healthz` | `{"ok":true}` |
| Internet (laptop) → app `/referrals` without a session | 303 redirect to `/login` |

## Requirement 1: admin account

`python -m pantry.cli create-admin` run on the app host. Row in RDS afterwards:

```
admin admin $argon2id$v=19$m=65536,t=3,p=4...
```

## Requirements 2–4: volunteer signs in, generates, saves

Rows in RDS after `volunteer1` (created by the admin on the Accounts page) generated and saved a sheet in a separate (incognito) browser session:

```
users: [(1, 'admin', 'admin'), (2, 'volunteer1', 'user')]
sheet 1 owner_id 2 volunteer1 saved 27330 ms 361 160
```

App log on the app host (`journalctl -u pantry`):

```
06:31:07 INFO pantry.llm vllm_request model=Qwen/Qwen2.5-0.5B-Instruct rows=2 latency_ms=27330 prompt_tokens=361 completion_tokens=160
06:31:07 "POST /referrals HTTP/1.0" 303 See Other
06:35:33 "POST /sheets/1/save HTTP/1.0" 303 See Other
```

## Operational measurement

One traced request: Hope Street, Tuesday 17:00–23:59 (2 kept rows), sent from the app host to vLLM over the VPC private network.

| | Value |
|---|---|
| Model | Qwen/Qwen2.5-0.5B-Instruct (CPU, m7i-flex.large) |
| Elapsed time, request sent → full response received | 27.3 s (27,330 ms), first version; 11.7 s after the redesign below |
| Tokens | 361 prompt + 160 completion |
| Throughput implied | ≈ 5.9 completion tokens/s for one request |
| How measured | `time.perf_counter()` around the non-streaming `chat.completions.create` call in `pantry/llm.py` |

## Prompt revision found during deployment

| Prompt | Latency | Tokens | Output |
|---|---|---|---|
| Prose instructions (first version) | 27.8 s | 342 + 154 | Facts correct, but written as a markdown table; required first/last lines missing |
| Fill-in template (second version, later replaced) | 27.5 s | 361 + 160 | Intended sheet layout, all 8 automatic checks pass |

## Check A: logout, then submitting requires login

```
06:49:44 "POST /logout HTTP/1.0" 303 See Other
06:50:13 "POST /sheets/3/save HTTP/1.0" 401 Unauthorized      <- browser, after logout (screenshot 05)
06:51:17 "POST /referrals HTTP/1.0" 401 Unauthorized          <- curl from the internet, no session
sessions: [(1, 'admin', 'active'), (2, 'volunteer1', 'revoked'), (3, 'volunteer1', 'revoked')]
```

No `vllm_request` line appears after the logout.

## Check B: restart, then retrieve the saved sheet

```
06:51:18 systemd: Started pantry.service            <- sudo systemctl restart pantry
06:52:45 "POST /login HTTP/1.0" 303 See Other        <- volunteer1 signs in again
06:52:45 "GET /referrals HTTP/1.0" 200 OK
06:53:19 "GET /sheets/3 HTTP/1.0" 200 OK             <- saved sheet opens (screenshot 06)
```

## Check C: a regular user cannot create accounts

```
06:55:51 "GET /admin/users HTTP/1.0" 403 Forbidden    <- screenshot 07
06:59:32 "POST /admin/users HTTP/1.0" 403 Forbidden   <- fetch() creating "sneaky" (screenshot 08)
users: [(1, 'admin', 'admin'), (2, 'volunteer1', 'user')]
sneaky exists: False
```

## Check D: admin deletes the volunteer

```
07:01:55 "POST /admin/users/2/delete HTTP/1.0" 303 See Other   <- screenshot 09
users: [(1, 'admin')]
sheets: []
sessions: [(1, 1), (5, 1)]                                      <- only the admin's sessions remain
07:05:52 "GET /referrals HTTP/1.0" 303 See Other                <- volunteer's open session reloads -> /login
07:06:24 "POST /login HTTP/1.0" 401 Unauthorized                <- old credentials (screenshot 10)
```

## Prompt redesign after testing the real model

Check B's sheet (West End, 1 kept pantry, whole-sheet prompt) had an invented first entry ("Pantry Near West End"). The fact checks all passed because they only looked for missing facts. Experiments on the deployed server:

| Design | Request | Result |
|---|---|---|
| Whole-sheet fill-in template, 1 pantry (try 1) | West End Tue | 7 numbered entries, hit 400-token limit, 68.4 s |
| Whole-sheet fill-in template, 1 pantry (try 2) | West End Tue | 5 entries, invented "[Your Name]" entry, 33.9 s |
| Whole-sheet with one worked example | Hope Street Tue (2) | Copied "1 pantry", dropped Grace Hall Pantry |
| One paragraph per pantry, concurrent, 1 example | Hope Street Tue (2) | Correct layout, Grace Hall phone missing, 11.6 s |
| **One paragraph per pantry, concurrent, 2 examples + "Call <phone>" rule (deployed)** | 5 requests, 1–2 pantries | **All checks passed; 2 pantries 11.4 s, 1 pantry 9.2–9.9 s** |

An entry-count check was also added, and it flags the invented-entry failure.

After deploying the new version:

```
vllm_request model=Qwen/Qwen2.5-0.5B-Instruct rows=2 calls=2 latency_ms=11702 prompt_tokens=751 completion_tokens=122   all checks pass
vllm_request model=Qwen/Qwen2.5-0.5B-Instruct rows=1 calls=1 latency_ms=9920  prompt_tokens=369 completion_tokens=55    all checks pass
```

## Load test (design decision)

Run on the app host with the app's own `generate_sheet` (Hope Street, 2 pantries per sheet):

```
DB steps per request: median 1.7 ms, max 53.3 ms
concurrent= 1 sheets ( 2 vLLM calls): latency median 11.7 s | wall 11.7 s |  5.1 sheets/min |  10.4 completion tok/s | checks 1/1
concurrent= 5 sheets (10 vLLM calls): latency median 14.7 s | wall 14.7 s | 20.4 sheets/min |  41.4 completion tok/s | checks 5/5
concurrent=20 sheets (40 vLLM calls): latency median 23.1 s | wall 23.3 s | 51.4 sheets/min | 104.5 completion tok/s | checks 20/20
```

On the vLLM host during the run: `vllm container CPU 203.92% MEM 6.164GiB / 7.594GiB`, overall CPU 86% user + 14% system, 0% idle.

## Re-run on the final version

December 11, 2026, times UTC, from `journalctl -u pantry` on the app host and SQL on RDS.

```
18:19:51  verify1 created (id 6, role user, $argon2id$...)
18:23:04  vllm_request model=Qwen/Qwen2.5-0.5B-Instruct rows=2 calls=2 latency_ms=11239 prompt_tokens=751 completion_tokens=122
18:23:22  sheet 5 saved, owner_id 6
18:26:38  POST /logout -> session 44 revoked
          GET /referrals -> 303 /login ; POST /referrals -> 401 ; POST /chat -> 401
18:28:02  systemctl restart pantry
18:35:00  systemctl restart pantry (pid 24922 -> 25100)
18:35:42  POST /login 303 ; 18:36:12 GET /sheets 200 ; 18:36:28 GET /sheets/5 200
18:38:15  GET /admin/users 403 ; 18:38:55 GET /admin/users 403
18:40:15  POST /admin/users 403
          SQL: accounts named like 'sneaky' = 0 ; users = admin, volunteer1, volunteer2, verify1
21:12:09  POST /admin/users/6/delete 303 ; GET /admin/users?msg=user-deleted 200
          SQL: users where username='verify1' = 0 ; sessions user 6 = 0 ; chat_messages owner 6 = 0 ; sheets id 5 = 0
21:16:42  GET /sheets/5 303 -> GET /login 200   (open tab of the deleted user)
21:16:59  POST /login 401 Unauthorized         (deleted credentials)
```

## Measurement with the real DMV directory

December 11, 2026, run on the app host with the app's own `find_matches` and `generate_sheet` (no sheet saved):

```
vllm_request model=Qwen/Qwen2.5-0.5B-Instruct rows=2 calls=2 latency_ms=14266 prompt_tokens=832 completion_tokens=160
vllm_request model=Qwen/Qwen2.5-0.5B-Instruct rows=5 calls=5 latency_ms=22262 prompt_tokens=2165 completion_tokens=484
DB directory filter median ms: 1.4
RESULT Northwest DC Monday 2 pantries 14266 ms 832 + 160 tokens; failed checks: 0
RESULT Arlington, VA Wednesday 5 pantries 22262 ms 2165 + 484 tokens; failed checks: 0
```
