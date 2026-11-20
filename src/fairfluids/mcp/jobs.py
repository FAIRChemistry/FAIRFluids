"""Detached jobs, for work that takes longer than a tool call may.

An MCP client gives up on a request after a while (``-32001``), and when it
does, whatever the server was running for that request goes with it. MinerU
took about 15 s per page on a CPU (MinerU 3), so a real paper outlasted the request: the
parse was killed and the workspace was left created but empty.

A job therefore runs in a process of its own, in its own session, so it
outlives both the request and the server. Like the workspace, it keeps no state
in memory — a job is a directory::

    <jobs dir>/<job_id>/
      job.json    # kind, arguments, state, pid, timestamps, result or error
      log.txt     # everything the worker and its children printed

The worker does the whole piece of work, storing included, so the result is in
place whether or not anyone asks for it. A status call only reads the file; it
also notices a worker that died without saying so (killed, out of memory, the
machine restarted) and records that, rather than reporting ``running`` forever.

The worker is ``python -m fairfluids.mcp.jobs <job_dir>``. Its output goes to
``log.txt``, never to the server's stdout, which is the MCP transport.
"""

from __future__ import annotations

import importlib
import json
import os
import secrets
import signal
import subprocess
import sys
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

JOB_FILE = "job.json"
LOG_FILE = "log.txt"

#: States a job can no longer leave.
FINISHED = ("succeeded", "failed", "cancelled")

#: What a job kind runs, as ``module:function``. The function takes the job's
#: arguments as keywords and returns a dict; a dict with an ``"error"`` key is a
#: failure, as everywhere else in the pipeline.
RUNNERS = {
    "ingest_pdf": "fairfluids.mcp.pipeline:run_ingest_job",
}

#: How long a job may sit without a pid before it counts as never started.
_START_GRACE_S = 30.0

#: Workers this process started, so their exit can be reaped. An exited child
#: that nobody waited for is a zombie, and a zombie still answers ``kill(pid, 0)``.
_CHILDREN: dict[int, subprocess.Popen] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_time(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


@contextmanager
def _locked(job_dir: Path) -> Iterator[None]:
    """Serialise read-modify-writes of one job file across processes."""
    handle = open(job_dir / ".lock", "a")  # noqa: SIM115 — held for the block
    try:
        try:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
        except ImportError:  # pragma: no cover - no fcntl on Windows
            pass
        yield
    finally:
        handle.close()


def _read(job_dir: Path) -> dict:
    return json.loads((job_dir / JOB_FILE).read_text(encoding="utf-8"))


def _write(job_dir: Path, job: dict) -> None:
    path = job_dir / JOB_FILE
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(job, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)


def _update(job_dir: Path, *, only_if: Optional[tuple[str, ...]] = None, **fields: Any) -> dict:
    """Merge *fields* into the job file; skip it if the state is not in *only_if*."""
    with _locked(job_dir):
        job = _read(job_dir)
        if only_if is not None and job.get("state") not in only_if:
            return job
        job.update(fields)
        _write(job_dir, job)
        return job


def _resolve(target: str):
    module, _, attr = target.partition(":")
    return getattr(importlib.import_module(module), attr)


# ---------------------------------------------------------------------------
# Starting and watching
# ---------------------------------------------------------------------------


def start(jobs_dir: Path, kind: str, args: dict, *, label: Optional[str] = None) -> dict:
    """Start a job and return its record at once; the work runs elsewhere."""
    if kind not in RUNNERS:
        raise ValueError(f"unknown job kind {kind!r}; known: {sorted(RUNNERS)}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    job_id = f"{kind}-{stamp}-{secrets.token_hex(3)}"
    job_dir = Path(jobs_dir) / job_id
    job_dir.mkdir(parents=True)
    _write(job_dir, {
        "job_id": job_id,
        "kind": kind,
        "label": label,
        "args": args,
        "state": "queued",
        "created": _now(),
    })

    # The worker must import this package even when it is run from a checkout
    # rather than installed, so its source root goes on the path.
    import fairfluids

    env = dict(os.environ)
    src_root = str(Path(fairfluids.__file__).resolve().parents[1])
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (src_root, env.get("PYTHONPATH")) if p
    )
    env.setdefault("PYTHONUNBUFFERED", "1")

    with open(job_dir / LOG_FILE, "ab") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "fairfluids.mcp.jobs", str(job_dir)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            # Its own session: a cancelled request or a restarted server does not
            # take it down, and cancel_job can stop it together with MinerU.
            start_new_session=True,
            close_fds=True,
        )
    _CHILDREN[proc.pid] = proc
    return _update(job_dir, pid=proc.pid)


def _alive(pid: int, job_dir: Path) -> bool:
    proc = _CHILDREN.get(pid)
    if proc is not None:
        return proc.poll() is None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    proc_dir = Path(f"/proc/{pid}")
    if proc_dir.is_dir():
        try:
            state = (proc_dir / "stat").read_text().rsplit(")", 1)[1].split()[0]
            if state == "Z":
                return False
            # A recycled pid belongs to some other program.
            cmdline = (proc_dir / "cmdline").read_bytes().replace(b"\0", b" ")
            return str(job_dir).encode() in cmdline
        except (OSError, IndexError):
            pass
    return True


def _log_tail(job_dir: Path, n_chars: int = 1500) -> str:
    path = job_dir / LOG_FILE
    if not path.exists():
        return ""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - n_chars))
        return fh.read().decode("utf-8", errors="replace")


def status(job_dir: Path, *, log_chars: int = 1500) -> dict:
    """The job's record, with a dead worker noticed and its elapsed time."""
    job_dir = Path(job_dir)
    job = _read(job_dir)
    if job.get("state") not in FINISHED:
        pid = job.get("pid")
        created = _parse_time(job.get("created")) or time.time()
        if pid is None:
            dead = time.time() - created > _START_GRACE_S
        else:
            dead = not _alive(int(pid), job_dir)
        if dead:
            job = _update(
                job_dir,
                only_if=("queued", "running"),
                state="failed",
                finished=_now(),
                error="the worker process is gone before it finished — killed, out of "
                      "memory, or the machine restarted. See log_tail.",
            )
    start_t = _parse_time(job.get("started") or job.get("created"))
    end_t = _parse_time(job.get("finished")) or time.time()
    if start_t is not None:
        job["elapsed_s"] = round(end_t - start_t, 1)
    if log_chars:
        job["log_tail"] = _log_tail(job_dir, log_chars)
    return job


def wait(job_dir: Path, seconds: float, *, poll: float = 0.25) -> dict:
    """Wait up to *seconds* for the job to finish; return its status either way."""
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        job = status(job_dir, log_chars=0)
        if job["state"] in FINISHED or time.monotonic() >= deadline:
            return status(job_dir)
        time.sleep(poll)


def cancel(job_dir: Path) -> dict:
    """Stop a running job, and every process it started."""
    job = status(job_dir, log_chars=0)
    if job["state"] in FINISHED:
        return status(job_dir)
    pid = job.get("pid")
    if pid is not None and _alive(int(pid), Path(job_dir)):
        try:
            os.killpg(int(pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        proc = _CHILDREN.get(int(pid))
        if proc is not None:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(int(pid), signal.SIGKILL)
    _update(
        Path(job_dir), only_if=("queued", "running"), state="cancelled", finished=_now()
    )
    return status(job_dir)


def list_jobs(jobs_dir: Path) -> list[dict]:
    """Every job under *jobs_dir*, oldest first, without log tails."""
    jobs_dir = Path(jobs_dir)
    if not jobs_dir.is_dir():
        return []
    out = []
    for job_dir in sorted(jobs_dir.iterdir()):
        if (job_dir / JOB_FILE).exists():
            out.append(status(job_dir, log_chars=0))
    return out


def running(jobs_dir: Path) -> list[dict]:
    """The jobs under *jobs_dir* that are still queued or running."""
    return [j for j in list_jobs(jobs_dir) if j["state"] not in FINISHED]


# ---------------------------------------------------------------------------
# The worker
# ---------------------------------------------------------------------------


def run(job_dir: Path) -> int:
    """Do the job described in *job_dir*. Runs in the detached worker process."""
    job_dir = Path(job_dir)
    job = _update(job_dir, state="running", pid=os.getpid(), started=_now())
    print(f"[{_now()}] {job['kind']} {job['job_id']} started", flush=True)
    try:
        result = _resolve(RUNNERS[job["kind"]])(**job["args"])
    except BaseException as exc:  # noqa: BLE001 — everything is recorded, nothing escapes
        traceback.print_exc()
        _update(
            job_dir, only_if=("running",), state="failed", finished=_now(),
            error=f"{type(exc).__name__}: {exc}",
        )
        return 1
    failed = isinstance(result, dict) and "error" in result
    _update(
        job_dir,
        only_if=("running",),
        state="failed" if failed else "succeeded",
        finished=_now(),
        result=result,
        **({"error": result["error"]} if failed else {}),
    )
    print(f"[{_now()}] {'failed' if failed else 'succeeded'}", flush=True)
    return 1 if failed else 0


def main(argv: Optional[list[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m fairfluids.mcp.jobs <job_dir>", file=sys.stderr)
        return 2
    return run(Path(argv[0]))


if __name__ == "__main__":
    sys.exit(main())
