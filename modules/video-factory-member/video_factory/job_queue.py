"""Durable, idempotent queue shared by Telegram commands and the render worker."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from runtime import RuntimePaths, runtime_from_env

try:
    from make_reel import _repair_mojibake_tree
except Exception:
    def _repair_mojibake_tree(obj):  # type: ignore[misc]
        return obj


STATUSES = ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED")


class JobQueue:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=30000")
        return con

    @contextmanager
    def _connection(self):
        con = self._connect()
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def _init_db(self) -> None:
        with self._connection() as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    job_key TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    result TEXT,
                    error TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL
                )
                """
            )
            con.execute("CREATE INDEX IF NOT EXISTS jobs_status_idx ON jobs(status, created_at)")

    def submit(self, payload: dict[str, Any], job_key: str | None = None) -> dict[str, Any]:
        payload = _repair_mojibake_tree(payload)
        now = time.time()
        base_id = str(payload.get("job_id") or "").strip()
        ver = str(payload.get("version") or "").strip()
        default_key = f"{base_id}-{ver}" if (base_id and ver and not base_id.endswith(f"-{ver}")) else base_id
        key = job_key or default_key or str(uuid.uuid4())
        job_id = str(uuid.uuid4())
        payload_json = json.dumps(payload, ensure_ascii=False)
        requeued_id: str | None = None
        with self._connection() as con:
            existing = con.execute("SELECT * FROM jobs WHERE job_key=?", (key,)).fetchone()
            if existing:
                decoded = self._decode(existing)
                if decoded["status"] != "RUNNING" and (
                    decoded["status"] in ("FAILED", "CANCELLED") or decoded.get("payload") != payload
                ):
                    con.execute(
                        "UPDATE jobs SET status='QUEUED', payload=?, result=NULL, error=NULL, started_at=NULL, finished_at=NULL, updated_at=? WHERE id=?",
                        (payload_json, now, decoded["id"]),
                    )
                    requeued_id = str(decoded["id"])
                else:
                    return decoded
            else:
                con.execute(
                    "INSERT INTO jobs(id, job_key, status, payload, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                    (job_id, key, "QUEUED", payload_json, now, now),
                )
        return self.get(requeued_id or job_id)

    def get(self, job_id: str) -> dict[str, Any]:
        with self._connection() as con:
            row = con.execute("SELECT * FROM jobs WHERE id=? OR job_key=?", (job_id, job_id)).fetchone()
        if not row:
            raise KeyError(f"Unknown video job: {job_id}")
        return self._decode(row)

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connection() as con:
            rows = con.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [self._decode(row) for row in rows]

    def claim_next(self) -> dict[str, Any] | None:
        with self._connection() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT * FROM jobs WHERE status='QUEUED' ORDER BY created_at LIMIT 1").fetchone()
            if not row:
                con.commit()
                return None
            now = time.time()
            con.execute(
                "UPDATE jobs SET status='RUNNING', attempts=attempts+1, started_at=?, updated_at=? WHERE id=?",
                (now, now, row["id"]),
            )
            con.commit()
        return self.get(row["id"])

    def finish(self, job_id: str, status: str, result: dict[str, Any] | None = None, error: str = "") -> dict[str, Any]:
        if status not in ("SUCCEEDED", "FAILED", "CANCELLED"):
            raise ValueError(f"Invalid terminal status: {status}")
        now = time.time()
        with self._connection() as con:
            con.execute(
                "UPDATE jobs SET status=?, result=?, error=?, finished_at=?, updated_at=? WHERE id=?",
                (status, json.dumps(result, ensure_ascii=False) if result is not None else None, error[:2000], now, now, job_id),
            )
        return self.get(job_id)

    def cancel(self, job_id: str) -> dict[str, Any]:
        now = time.time()
        with self._connection() as con:
            con.execute(
                "UPDATE jobs SET status='CANCELLED', finished_at=?, updated_at=? WHERE (id=? OR job_key=?) AND status='QUEUED'",
                (now, now, job_id, job_id),
            )
        return self.get(job_id)

    def retry(self, job_id: str) -> dict[str, Any]:
        now = time.time()
        with self._connection() as con:
            con.execute(
                "UPDATE jobs SET status='QUEUED', error=NULL, result=NULL, finished_at=NULL, updated_at=? WHERE (id=? OR job_key=?) AND status='FAILED'",
                (now, job_id, job_id),
            )
        return self.get(job_id)

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        for field in ("payload", "result"):
            if result.get(field):
                result[field] = json.loads(result[field])
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenClaw Video Factory job queue")
    parser.add_argument("command", choices=("submit", "status", "list", "cancel", "retry"))
    parser.add_argument("value", nargs="?")
    parser.add_argument("--payload", type=Path)
    parser.add_argument("--state-dir")
    parser.add_argument("--approved", action="store_true", help="Confirm user approved script")
    args = parser.parse_args()
    paths = RuntimePaths.from_state_dir(args.state_dir).ensure() if args.state_dir else runtime_from_env()
    queue = JobQueue(paths.queue_db)
    if args.command == "submit":
        if not args.payload:
            parser.error("submit requires --payload JSON")
        raw_payload = json.loads(args.payload.read_text(encoding="utf-8-sig"))
        payload = _repair_mojibake_tree(raw_payload)
        if args.approved and payload.get("approved") is not True:
            payload["approved"] = True
        if payload != raw_payload or args.approved:
            try:
                args.payload.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except OSError:
                pass
        if payload.get("approved") is not True and os.environ.get("VIDEO_FACTORY_AUTO_APPROVE") != "1":
            print(
                json.dumps(
                    {
                        "ok": False,
                        "stage": "awaiting-script-approval",
                        "error": (
                            "BẮT BUỘC DUYỆT KỊCH BẢN TRƯỚC KHI SUBMIT HÀNG ĐỢI: "
                            "Hãy gửi kịch bản cho anh chủ duyệt 1 lần trước. Sau khi anh chủ đồng ý mới đặt \"approved\": true (hoặc truyền --approved)."
                        ),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 2
        result = queue.submit(payload, args.value)
    elif args.command == "status":
        result = queue.get(args.value or "")
    elif args.command == "list":
        result = queue.list()
    elif args.command == "cancel":
        result = queue.cancel(args.value or "")
    else:
        result = queue.retry(args.value or "")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
