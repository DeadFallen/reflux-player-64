"""Stop a Linux build process group before it consumes the reserved disk space."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from e050_disk import DiskBudget, DiskBudgetError, UE_RESERVE


def budgets(paths, reserve_bytes, reserve_inodes):
    seen = set()
    for path in paths:
        path = Path(path).resolve()
        while not path.exists():
            path = path.parent
        device = path.stat().st_dev
        if device not in seen:
            seen.add(device)
            yield DiskBudget(path, reserve_bytes=reserve_bytes, reserve_inodes=reserve_inodes)


def terminate_group(process):
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        process.poll()  # Reap the group leader once it exits.
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def run(command, guards, interval=1):
    for budget in guards:
        budget.check()
    process = subprocess.Popen(command, start_new_session=True)
    try:
        while True:
            try:
                status = process.wait(timeout=interval)
            except subprocess.TimeoutExpired:
                for budget in guards:
                    budget.check()
                continue
            for budget in guards:
                budget.check()
            return status if status >= 0 else 128 - status
    except BaseException:
        terminate_group(process)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", action="append", required=True, type=Path)
    parser.add_argument("--phase", required=True)
    parser.add_argument("--reserve-bytes", type=int, default=UE_RESERVE)
    parser.add_argument("--reserve-inodes", type=int, default=1024)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or min(args.reserve_bytes, args.reserve_inodes) < 0:
        parser.error("expected a command and non-negative reserves")

    def interrupt(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    guards = []
    try:
        guards = list(budgets(args.path, args.reserve_bytes, args.reserve_inodes))
        return run(command, guards)
    except DiskBudgetError as exc:
        print(f"disk_stop phase={args.phase}: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        for i, budget in enumerate(guards):
            print("disk_sample " + json.dumps({"phase": args.phase, "filesystem": i, **budget.record()}),
                  file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
