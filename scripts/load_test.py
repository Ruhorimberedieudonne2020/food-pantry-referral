"""Send N referral requests at once through the public app and report
latency, to see which component limits throughput.

    python scripts/load_test.py --base-url http://<APP_PUBLIC_IP> \
        --username <VOLUNTEER> --password <PASSWORD> --concurrency 1
    python scripts/load_test.py ... --concurrency 20

Each request goes browser -> Nginx -> FastAPI -> RDS + vLLM, exactly like
a volunteer pressing the button. Drafts it creates are discarded afterwards.
"""

import argparse
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

FORM = {"neighborhood": "Hope Street", "weekday": "1", "window_start": "17:00", "window_end": "23:59"}


def one_request(base_url: str, cookies: httpx.Cookies) -> tuple[float, int, str | None]:
    with httpx.Client(base_url=base_url, cookies=cookies, timeout=600, follow_redirects=False) as c:
        start = time.perf_counter()
        r = c.post("/referrals", data=FORM)
        elapsed = time.perf_counter() - start
        location = r.headers.get("location")
        if r.status_code == 303 and location:
            c.post(f"{location}/discard")
        return elapsed, r.status_code, location


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--base-url", required=True)
    p.add_argument("--username", required=True)
    p.add_argument("--password", required=True)
    p.add_argument("--concurrency", type=int, default=1)
    args = p.parse_args()

    with httpx.Client(base_url=args.base_url, follow_redirects=False) as c:
        r = c.post("/login", data={"username": args.username, "password": args.password})
        if r.status_code != 303:
            raise SystemExit(f"Login failed: HTTP {r.status_code}")
        cookies = c.cookies

    wall_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(lambda _: one_request(args.base_url, cookies), range(args.concurrency)))
    wall = time.perf_counter() - wall_start

    times = sorted(t for t, status, _ in results if status == 303)
    failures = [status for _, status, _ in results if status != 303]
    print(f"requests={args.concurrency} ok={len(times)} failed={len(failures)} {failures or ''}")
    if times:
        print(f"latency_s min={times[0]:.2f} median={statistics.median(times):.2f} max={times[-1]:.2f}")
        print(f"wall_clock_s={wall:.2f} throughput_req_per_min={len(times) / wall * 60:.1f}")


if __name__ == "__main__":
    main()
