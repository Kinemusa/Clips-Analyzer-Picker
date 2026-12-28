"""Job state persistence and Windows detached worker lifecycle."""
from __future__ import annotations
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from clips_hamcuu.config import JOBS_DIR
from clips_hamcuu.schemas import JobState
from clips_hamcuu.utils import atomic_write_json, generate_job_id, now_iso, read_json


def create_job_dir(job_id: str | None = None, output_dir: Path | None = None) -> tuple[str, Path]:
    jid = job_id or generate_job_id()
    path = Path(output_dir) if output_dir else JOBS_DIR / jid
    path.mkdir(parents=True, exist_ok=True)
    return jid, path


def infer_existing_job_dir(artifact_path: Path) -> tuple[str | None, Path | None]:
    p = Path(artifact_path).resolve()
    for parent in (p.parent, *p.parents):
        if (parent / "state.json").is_file():
            return parent.name, parent
    return None, None


def init_state(job_id: str, command: str, job_dir: Path, status: str = "queued") -> JobState:
    state = JobState(job_id=job_id, command=command, status=status, stage="queued", started_at=now_iso(), updated_at=now_iso(), artifacts={"job_dir": str(job_dir.resolve())})
    atomic_write_json(Path(job_dir) / "state.json", state.model_dump())
    return state


def update_state(job_dir: Path, **updates: Any) -> JobState:
    path = Path(job_dir) / "state.json"
    payload = read_json(path) if path.exists() else {}
    payload.update(updates)
    payload["updated_at"] = now_iso()
    if payload.get("status") in {"completed", "completed_with_errors", "failed", "cancelled"}:
        payload.setdefault("finished_at", now_iso())
    state = JobState.model_validate(payload)
    atomic_write_json(path, state.model_dump())
    return state


def read_state(job_id_or_dir: str | Path) -> JobState:
    p = Path(job_id_or_dir)
    if not p.is_dir():
        p = JOBS_DIR / str(job_id_or_dir)
    return JobState.model_validate(read_json(p / "state.json"))


def list_jobs(limit: int = 20) -> list[JobState]:
    found = []
    if JOBS_DIR.exists():
        for path in JOBS_DIR.iterdir():
            state_path = path / "state.json"
            if path.is_dir() and state_path.is_file():
                try:
                    found.append(JobState.model_validate(read_json(state_path)))
                except Exception:
                    continue
    found.sort(key=lambda x: x.updated_at, reverse=True)
    return found[:max(0, limit)]


def spawn_background_worker(argv: list[str], job_dir: Path) -> dict[str, Any]:
    job_dir = Path(job_dir)
    log_path = job_dir / "run.log"
    log_file = open(log_path, "a", encoding="utf-8")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    executable = sys.executable
    cmd = [executable, "-m", "clips_hamcuu.cli", *argv]
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT, creationflags=flags, close_fds=True, cwd=str(Path(__file__).resolve().parent.parent))
    log_file.close()
    return {"job_id": job_dir.name, "pid": proc.pid, "state_path": str((job_dir / "state.json").resolve()), "log_path": str(log_path.resolve())}


def cancel_job(job_id: str) -> JobState:
    job_dir = JOBS_DIR / job_id
    state = read_state(job_dir)
    if state.status in {"completed", "completed_with_errors", "failed", "cancelled"}:
        return state
    if state.pid:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(state.pid)], capture_output=True, text=True, timeout=30)
    return update_state(job_dir, status="cancelled", stage="cancelled", detail="Cancelled by user.")
