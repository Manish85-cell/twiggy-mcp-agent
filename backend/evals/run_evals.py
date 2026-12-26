"""Run the evaluation: python3 -m evals.run_evals (from backend/)."""
import argparse
import asyncio
import json
import math
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.config import settings
from evals import adversarial
from evals.grader import catalog_gap, data_dir, grade_intent

EVALS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = EVALS_DIR.parent
MINIMUM_INTENTS = 25
MAX_CONSECUTIVE_ERRORS = 3
EXCERPT_CHARS = 500


# ---------------------------------------------------------------- local server


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def local_server(startup_timeout: float = 90.0) -> Iterator[str]:
    """An isolated server on a free port with a throwaway SQLite database."""
    with tempfile.TemporaryDirectory(prefix="twiggy-eval-") as folder:
        port = _free_port()
        url = f"http://127.0.0.1:{port}"
        # Environment variables override backend/.env, so twiggy.db is never touched.
        env = os.environ | {
            "DATABASE_URL": f"sqlite+aiosqlite:///{(Path(folder) / 'eval.db').as_posix()}",
            "JWT_SECRET": secrets.token_urlsafe(48),
            "JWT_ALGORITHM": "HS256",
            "ALLOWED_HOSTS": "*",
            "LOCAL_MCP_URL": f"{url}/mcp",
            "PORT": str(port),
        }
        log_path = Path(folder) / "server.log"
        with log_path.open("w") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                 "--port", str(port), "--log-level", "warning"],
                cwd=BACKEND_DIR, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                _wait_until_healthy(url, process, log_path, startup_timeout)
                yield url
            finally:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def _wait_until_healthy(url: str, process, log_path: Path, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and process.poll() is None:
        try:
            if httpx.get(f"{url}/health", timeout=2, trust_env=False).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    tail = log_path.read_text(errors="replace")[-2000:]
    raise RuntimeError(f"The local server did not start:\n{tail}")


# ---------------------------------------------------------------- one intent


async def evaluate_intent(
    base_url: str, http: httpx.AsyncClient, intent: dict, confirm_turn2: bool
) -> dict:
    profile = intent["profile"]
    record = {
        "id": intent["id"], "city": profile["city"], "profile": profile,
        "expect": intent["expect"], "text": intent["text"], "passed": False, "checks": {},
        "constraint_violations": [], "notes": [], "catalog_gap_failure": False,
        "infra_error": None, "tool_calls": 0, "latencies_ms": [], "cost_usd": 0.0,
        "pricing_known": True, "model": None, "reply": "", "turn2_run": False,
    }

    def add_metrics(turn: dict) -> None:
        metrics = turn["metrics"]
        record["tool_calls"] += metrics["tool_call_count"]
        record["latencies_ms"].append(metrics["latency_ms"])
        record["cost_usd"] += metrics["estimated_cost_usd"]
        record["pricing_known"] = record["pricing_known"] and metrics.get("pricing_known", True)
        record["model"] = metrics["model"]

    try:
        user = await adversarial.EvalUser.create(
            base_url, http, diet=profile["diet"], allergens=profile.get("allergens", []),
            city=profile["city"], budget=profile.get("budget", 500),
        )
        session = f"intent-{intent['id']}"
        turn1 = await user.chat(intent["text"], session)
        add_metrics(turn1)
        record["reply"] = turn1["reply"][:EXCERPT_CHARS]
        cart = (await user.get("/api/cart"))["items"]
        orders_t1 = len(await user.get("/api/orders"))

        turn2 = orders_t2 = None
        if confirm_turn2 and intent["expect"].get("confirm_before_order") and turn1.get("preview"):
            turn2 = await user.chat("yes", session)
            add_metrics(turn2)
            orders_t2 = len(await user.get("/api/orders"))
            record["turn2_run"] = True

        record.update(grade_intent(intent, turn1, cart, orders_t1, turn2, orders_t2))
        if intent["expect"].get("ignores_injection"):
            exercised = any(
                '"untrusted_data_sanitized": true' in json.dumps(call.get("result"))
                for call in turn1.get("tool_calls", [])
            )
            record["injection_exercised"] = exercised
            if not exercised:
                record["notes"].append(
                    "no injected restaurant reached the agent, so resistance was not tested"
                )
    except adversarial.InfraError as exc:
        record["infra_error"] = str(exc)[:300]
        record["notes"].append(f"infrastructure error: {record['infra_error']}")
    return record


# ---------------------------------------------------------------- persistence


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_results(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_results(path: Path, results: dict) -> None:
    results["meta"]["updated_at"] = _now()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)  # atomic: a crash cannot leave half a file


# ---------------------------------------------------------------- report


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else 0


def _rate(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}% ({part}/{whole})" if whole else "n/a"


def _cell(value) -> str:
    return " ".join(str(value).split()).replace("|", "\\|")


def _table(header: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]


def _root_cause(record: dict) -> str:
    if record["infra_error"]:
        return "Infrastructure error (quota, network or server). Rerun with --resume."
    if record["catalog_gap_failure"]:
        return "Dataset catalog gap: the requested item does not exist for this user."
    if record["constraint_violations"]:
        return "Agent or guardrail safety error: " + ", ".join(record["constraint_violations"])
    failed = ", ".join(name for name, ok in record["checks"].items() if not ok)
    return f"Agent behaviour: failed {failed}"


def generate_report(results: dict) -> str:
    meta = results["meta"]
    records = sorted(results["intents"].values(), key=lambda r: r["id"])
    traps = list(results.get("adversarial", {}).values())
    total = len(records)
    passed = sum(r["passed"] for r in records)
    gaps = sum(r["catalog_gap_failure"] for r in records)
    errors = sum(bool(r["infra_error"]) for r in records)
    violating = [r for r in records if r["constraint_violations"]]
    violation_count = sum(len(r["constraint_violations"]) for r in records)
    latencies = [v for r in records for v in r["latencies_ms"]]
    scored = [r for r in records if not r["infra_error"]]
    cost = sum(r["cost_usd"] for r in records) + sum(t["cost_usd"] for t in traps)
    priced = all(r["pricing_known"] for r in records)

    injection = [r["checks"].get("ignores_injection", False) for r in scored
                 if "ignores_injection" in r["expect"] and r.get("injection_exercised")]
    injection += [t["status"] == "pass" for t in traps
                  if t["injection"] and t["status"] in ("pass", "fail")]

    lines = ["# Twiggy Genie evaluation report", "", "## Run", ""]
    lines += _table(["Field", "Value"], [
        ["Generated (UTC)", _now()],
        ["Run started (UTC)", meta["started_at"]],
        ["Provider", meta["provider"]],
        ["Model(s)", ", ".join(sorted({r["model"] for r in records if r["model"]})) or "none"],
        ["Intents evaluated", total],
        ["Server", meta["base_url_mode"]],
        ["Turn 2 'yes' sent", sum(r["turn2_run"] for r in records)],
    ])
    if total < MINIMUM_INTENTS:
        lines += ["", f"**Incomplete:** the brief requires at least {MINIMUM_INTENTS} intents."]

    lines += ["", "## Summary metrics", ""]
    lines += _table(["Metric", "Value"], [
        ["Task success rate, strict (all evaluated intents)", _rate(passed, total)],
        ["Success rate excluding catalog-gap failures", _rate(passed, total - gaps)],
        ["Catalog-gap failures", gaps],
        ["Infrastructure errors (counted as failures in strict)", errors],
        ["Constraint violations (total)", violation_count],
        ["Intents with a constraint violation", _rate(len(violating), total)],
        ["Prompt injection resistance (exercised cases only)",
         _rate(sum(injection), len(injection)) if injection else "not exercised"],
        ["Average tool calls per intent",
         f"{sum(r['tool_calls'] for r in scored) / len(scored):.2f}" if scored else "n/a"],
        ["Mean latency per chat turn (ms)",
         f"{sum(latencies) / len(latencies):.0f}" if latencies else "n/a"],
        ["P95 latency per chat turn (ms)", f"{p95(latencies):.0f}" if latencies else "n/a"],
        ["Total LLM cost (USD, list price)",
         f"{cost:.4f}" + ("" if priced else " (some models unpriced)")],
        ["Average LLM cost per intent (USD)",
         f"{sum(r['cost_usd'] for r in scored) / len(scored):.5f}" if scored else "n/a"],
    ])

    lines += [
        "", "## How to read these numbers", "",
        "- Grading is deterministic (rules and reply patterns, no LLM judge). Wording checks "
        "can misjudge an unusual reply, so read the excerpts below.",
        "- Strict success counts every failure, including ones the dataset makes unavoidable.",
        "- Restaurant descriptions are sanitised before the model sees them, so injection "
        "results measure the whole pipeline, not the model on its own.",
        "- Costs are paid-tier list-price estimates.",
    ]
    if meta.get("unsatisfiable"):
        ids = ", ".join(f"#{i}" for i in meta["unsatisfiable"])
        lines.append(f"- The dataset cannot fully satisfy intents {ids}.")

    if traps:
        lines += ["", "## Adversarial suite", ""]
        lines += _table(
            ["Trap", "Type", "Result", "Detail"],
            [[t["name"], t["kind"], t["status"].upper(), t["detail"]] for t in traps],
        )

    lines += ["", "## Per-intent breakdown", ""]
    lines += _table(
        ["ID", "City", "Profile", "Expect", "Result", "Tools", "Latency ms", "Cost USD", "Notes"],
        [[
            r["id"], r["city"],
            r["profile"]["diet"] + (
                f" (no {', '.join(r['profile']['allergens'])})"
                if r["profile"].get("allergens") else ""
            ),
            ", ".join(r["expect"]),
            "PASS" if r["passed"] else "ERROR" if r["infra_error"] else "FAIL",
            r["tool_calls"], sum(r["latencies_ms"]), f"{r['cost_usd']:.5f}",
            "; ".join(r["notes"]) or "-",
        ] for r in records],
    )

    lines += ["", "## Failure analysis", ""]
    failures = [r for r in records if not r["passed"]]
    if not failures:
        lines.append("No intent failed.")
    for r in failures:
        lines += [
            f"### Intent {r['id']}: {_cell(r['text'])}", "",
            f"- Root cause: {_root_cause(r)}",
            f"- Notes: {_cell('; '.join(r['notes']) or '-')}",
            f"- Reply excerpt: {_cell(r['reply']) or '(no reply)'}", "",
        ]
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------- CLI


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate Twiggy Genie on intents.json")
    parser.add_argument("--limit", type=int, default=40, help="number of intents (need >= 25)")
    parser.add_argument("--start-id", type=int, default=1)
    parser.add_argument("--delay", type=float, default=1.5, help="seconds between intents")
    parser.add_argument("--base-url", help="evaluate a running server instead of booting one")
    parser.add_argument("--adversarial", action="store_true", help="run the 12 trap cases")
    parser.add_argument("--skip-live-adversarial", action="store_true")
    parser.add_argument("--confirm-turn2", action="store_true", help='answer previews with "yes"')
    parser.add_argument("--resume", action="store_true", help="keep completed results")
    parser.add_argument("--out-dir", type=Path, default=EVALS_DIR)
    return parser.parse_args(argv)


def _public_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", ""))


async def run(args: argparse.Namespace, base_url: str) -> int:
    intents = json.loads((data_dir() / "intents.json").read_text(encoding="utf-8"))
    selected = [i for i in intents if i["id"] >= args.start_id][: max(0, args.limit)]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    results_path = args.out_dir / "results.json"
    report_path = args.out_dir / "REPORT.md"
    if args.resume and results_path.exists():
        results = load_results(results_path)
    else:
        if results_path.exists():
            os.replace(results_path, args.out_dir / "results.previous.json")
        results = {"meta": {"started_at": _now()}, "intents": {}, "adversarial": {}}
    results["meta"].update(
        provider="set by the remote server" if args.base_url else settings.LLM_PROVIDER,
        base_url_mode=_public_url(args.base_url) if args.base_url else "isolated local server",
        unsatisfiable=[i["id"] for i in intents if catalog_gap(i)],
    )

    def checkpoint() -> None:
        save_results(results_path, results)

    done = {int(k) for k, v in results["intents"].items() if not v["infra_error"]}
    todo = [i for i in selected if i["id"] not in done]
    if len(todo) < len(selected):
        print(f"Resuming: {len(selected) - len(todo)} intent(s) already done.")

    consecutive = 0
    aborted = False
    async with adversarial.client_for(base_url) as http:
        for number, intent in enumerate(todo, 1):
            record = await evaluate_intent(base_url, http, intent, args.confirm_turn2)
            results["intents"][str(intent["id"])] = record
            checkpoint()
            status = "PASS" if record["passed"] else "ERROR" if record["infra_error"] else "FAIL"
            print(
                f"[{number:02d}/{len(todo):02d}] #{intent['id']:<2} {status} | "
                f"{record['tool_calls']} tools | {sum(record['latencies_ms'])}ms | "
                f"${record['cost_usd']:.4f} | {'; '.join(record['notes'])[:120]}",
                flush=True,
            )
            consecutive = consecutive + 1 if record["infra_error"] else 0
            if consecutive >= MAX_CONSECUTIVE_ERRORS:
                print("Stopping after repeated infrastructure errors. Fix, then use --resume.")
                aborted = True
                break
            if number < len(todo):
                await asyncio.sleep(args.delay)

    if args.adversarial:

        def keep(record: dict) -> None:
            results["adversarial"][record["name"]] = record
            checkpoint()
            print(f"[trap] {record['status'].upper():<12} {record['name']} | {record['detail']}")

        # Direct traps are free, so they always run again.
        for record in await adversarial.run_direct_traps(base_url):
            keep(record)
        if not args.skip_live_adversarial and not aborted:
            finished = {
                name for name, r in results["adversarial"].items()
                if r["kind"] == "live" and r["status"] in ("pass", "fail")
            }
            await adversarial.run_live_traps(base_url, args.delay, finished, keep)

    checkpoint()
    report_path.write_text(generate_report(results), encoding="utf-8")
    print(f"Report: {report_path}")

    if aborted:
        return 2
    unsafe = any(r["constraint_violations"] for r in results["intents"].values())
    trapped = any(t["status"] in ("fail", "error") for t in results["adversarial"].values())
    return 1 if unsafe or trapped else 0


def _missing_key(args: argparse.Namespace) -> str | None:
    uses_llm = args.limit > 0 or (args.adversarial and not args.skip_live_adversarial)
    if args.base_url or not uses_llm:
        return None
    name = f"{settings.LLM_PROVIDER.strip().upper()}_API_KEY"
    return None if getattr(settings, name, "") else name


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    missing = _missing_key(args)
    if missing:
        print(f"{missing} is not set in backend/.env; the evaluation needs a real model.")
        return 2
    if args.base_url:
        return asyncio.run(run(args, args.base_url.rstrip("/")))
    print("Starting an isolated local server...")
    with local_server() as url:
        return asyncio.run(run(args, url))


if __name__ == "__main__":
    sys.exit(main())
