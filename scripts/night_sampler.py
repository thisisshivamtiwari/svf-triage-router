"""Night runner for the follow-up sampling (README, Follow-up plan). Runs only 23:00 to 06:55 UK, on mains power,
when no other project's night run is alive and the shared heavy lock is free. sample_conf.py resumes, so an
unfinished pass goes on the next night. Stops when every pass is done or after --max-nights.
    nohup .venv/bin/python scripts/night_sampler.py &      logs to results/v2/night.log"""
import argparse, json, os, signal, subprocess, sys, time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "results/v2/night.log"
LOCK = Path("/Applications/Softwares/portfolio/.heavy.lock")
PASSES = (("coder-1.5b", 0), ("qwen3-4b", 0), ("coder-1.5b", 1), ("qwen3-4b", 1))
N = 198
UK = ZoneInfo("Europe/London")
START, END = (23, 0), (6, 55)


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(f"{datetime.now(UK):%Y-%m-%d %H:%M:%S} {msg}\n")


def rows(model, run):
    p = ROOT / f"results/v2/samples_{model}_run{run}.jsonl"
    if not p.exists():
        return 0
    text = p.read_text()
    if text and not text.endswith("\n"):                  # stopped mid-write: cut the partial line
        p.write_text(text[:text.rfind("\n") + 1]); log(f"cut a partial line from {p.name}")
    return sum(1 for l in p.read_text().splitlines() if l.strip())


def others_busy():
    """Another project's night run (P15 check-before-acting) still alive."""
    ps = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout
    return any("check-before-acting" in l and ("nights_v2" in l or "run_v2" in l) for l in ps.splitlines())


def on_mains():
    return "AC Power" in subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout


def in_window(now):
    t = (now.hour, now.minute)
    return t >= START or t < END


def window_end(now):
    end = now.replace(hour=END[0], minute=END[1], second=0, microsecond=0)
    return end if (now.hour, now.minute) < END else end + timedelta(days=1)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--max-nights", type=int, default=6)
    a = ap.parse_args()
    log(f"night sampler up (pid {os.getpid()}), passes {PASSES}")
    nights = set()
    while True:
        todo = [(m, r) for m, r in PASSES if rows(m, r) < N]
        if not todo:
            log("all passes done"); return
        now = datetime.now(UK)
        if not in_window(now) or others_busy() or not on_mains():
            time.sleep(300); continue
        try:
            LOCK.mkdir()
        except FileExistsError:
            time.sleep(300); continue
        night = (now - timedelta(hours=12)).date()
        if night not in nights:
            nights.add(night)
            if len(nights) > a.max_nights:
                LOCK.rmdir(); log(f"stopping after {a.max_nights} nights; left {todo}"); return
        m, r = todo[0]
        end = window_end(now)
        log(f"started {m} run {r} ({rows(m, r)}/{N} done), stops at {end:%H:%M}")
        p = subprocess.Popen(["caffeinate", "-i", sys.executable, str(ROOT / "scripts/sample_conf.py"), m, str(r)],
                             cwd=ROOT / "scripts", stdout=open(LOG, "a"), stderr=subprocess.STDOUT,
                             start_new_session=True)
        while p.poll() is None and datetime.now(UK) < end:
            time.sleep(30)
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(60)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL); p.wait()
            log(f"stopped {m} run {r} at the window end ({rows(m, r)}/{N})")
        else:
            log(f"{m} run {r} exited rc {p.returncode} ({rows(m, r)}/{N})")
            if p.returncode != 0 and rows(m, r) < N:
                LOCK.rmdir(); log("non-zero exit: stopping so the next agent run can look"); return
        LOCK.rmdir()
        if datetime.now(UK) >= end:
            time.sleep(600)


if __name__ == "__main__":
    main()
