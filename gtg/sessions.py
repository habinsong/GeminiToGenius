"""호스트 세션과 로컬 작업을 연결하고 자동 재개의 상한을 관리합니다."""

from __future__ import annotations

import json
from pathlib import Path

from .store import Store
from .platforms import session_key as key
from .runner import status
from .spec import DEFAULT_RESUMES, MAX_RESUMES, validate


class Sessions:
    def __init__(self, store: Store):
        self.store = store
        self.db = store.connection
        # 훅은 모델 호출마다 실행될 수 있습니다. 구조가 이미 맞으면 쓰기 잠금을 잡지 않습니다.
        if {"last_stop", "turn_open", "signature"} <= self._columns():
            return
        self.db.execute("""CREATE TABLE IF NOT EXISTS sessions (
            key TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
            paused INTEGER NOT NULL DEFAULT 0, retries INTEGER NOT NULL DEFAULT 0,
            last_event TEXT, reason TEXT NOT NULL DEFAULT '', last_stop TEXT, turn_open INTEGER DEFAULT 1,
            signature TEXT
        )""")
        self.db.commit()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            columns = self._columns()
            if "last_stop" not in columns:
                self.db.execute("ALTER TABLE sessions ADD COLUMN last_stop TEXT")
            if "turn_open" not in columns:
                self.db.execute("ALTER TABLE sessions ADD COLUMN turn_open INTEGER")
            if "signature" not in columns:
                self.db.execute("ALTER TABLE sessions ADD COLUMN signature TEXT")

    def _columns(self) -> set:
        return {row[1] for row in self.db.execute("PRAGMA table_info(sessions)")}

    def start(self, session_key: str, workspace: Path, spec: dict) -> str:
        spec = validate(spec)
        workspace = workspace.resolve(strict=True)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            existing = self.get(session_key)
            if existing:
                task = self.store.task(existing["task_id"])
                if task["workspace"] == str(workspace) and task["spec"] == spec:
                    self.db.commit()
                    return task["id"]
            task_id = self.store.create(workspace, spec)
            self.bind(session_key, task_id)
            self.db.commit()
            return task_id
        except BaseException:
            self.db.rollback()
            raise

    def bind(self, session_key: str, task_id: str):
        self.store.task(task_id)
        with self.db:
            existing = self.get(session_key)
            if (existing and existing["task_id"] != task_id and not existing["paused"]
                    and not status(self.store, existing["task_id"])["verified"]):
                raise ValueError("다른 활성 작업이 있습니다. 이전 작업을 명시적으로 해제하세요.")
            # 같은 작업에 대한 재시도는 기존 상한과 중단 상태를 유지합니다.
            self.db.execute("INSERT INTO sessions(key, task_id, turn_open) VALUES (?, ?, 1) ON CONFLICT(key) DO NOTHING",
                            (session_key, task_id))
            if existing and existing["task_id"] != task_id:
                self.db.execute("UPDATE sessions SET task_id=?, paused=0, retries=0, last_event=NULL, reason='', last_stop=NULL, turn_open=1, signature=NULL WHERE key=?",
                                (task_id, session_key))

    def attach(self, session_key: str, task_id: str, workspace: Path, previous_host_stopped: bool = False):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            task = self.store.task(task_id)
            if Path(task["workspace"]) != workspace.resolve(strict=True):
                raise ValueError("작업과 현재 작업공간이 다릅니다.")
            existing = self.get(session_key)
            if existing and existing["task_id"] == task_id and not existing["paused"]:
                self.db.commit()
                return
            relevant = {task_id, existing["task_id"]} if existing else {task_id}
            if any(self.db.execute("SELECT 1 FROM runs WHERE task_id=? AND finished IS NULL", (value,)).fetchone()
                   for value in relevant):
                raise ValueError("실행 중인 검사가 있습니다. 종료 또는 명시적 복구 뒤 연결하세요.")
            if (existing and existing["task_id"] != task_id and not existing["paused"]
                    and not status(self.store, existing["task_id"])["verified"]):
                raise ValueError("현재 세션에 다른 활성 작업이 있습니다.")
            others = self.db.execute("SELECT turn_open FROM sessions WHERE task_id=? AND key<>? AND paused=0",
                                     (task_id, session_key)).fetchall()
            if any(row["turn_open"] != 0 for row in others) and not previous_host_stopped:
                raise ValueError("이전 호스트의 종료가 확인되지 않았습니다. 실제 종료를 확인한 경우에만 --previous-host-stopped를 사용하세요.")
            self.db.execute("UPDATE sessions SET paused=1, reason='이 작업의 연결을 다른 세션으로 옮겼습니다.' WHERE task_id=? AND key<>? AND paused=0",
                            (task_id, session_key))
            if existing:
                last_stop = existing["last_stop"] if existing["task_id"] == task_id else None
                self.db.execute("UPDATE sessions SET task_id=?, paused=0, retries=0, last_event=NULL, reason='', last_stop=?, turn_open=1, signature=NULL WHERE key=?",
                                (task_id, last_stop, session_key))
            else:
                self.db.execute("INSERT INTO sessions(key, task_id, turn_open) VALUES (?, ?, 1)", (session_key, task_id))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def get(self, session_key: str) -> dict | None:
        row = self.db.execute("SELECT * FROM sessions WHERE key=?", (session_key,)).fetchone()
        return dict(row) if row else None

    def for_task(self, task_id: str) -> list[dict]:
        rows = self.db.execute("SELECT key, paused, retries, reason, last_stop, turn_open FROM sessions WHERE task_id=? ORDER BY key", (task_id,))
        return [{**dict(row), "last_stop": json.loads(row["last_stop"]) if row["last_stop"] else None} for row in rows]

    def observe_stop(self, session_key: str, details: dict, event_id: str | None = None):
        turn_open = int(details.get("fully_idle") is False) if details["event"] == "Stop" else 0
        with self.db:
            cursor = self.db.execute("""UPDATE sessions SET last_stop=?, turn_open=
                CASE WHEN last_event=? AND turn_open=1 AND paused=0 THEN 1 ELSE ? END WHERE key=?""",
                                     (json.dumps(details), event_id, turn_open, session_key))
            if cursor.rowcount != 1:
                raise ValueError("연결된 작업이 없습니다.")

    def observe_start(self, session_key: str):
        """새 턴이 시작되면 중복 종료 판정의 기준도 비웁니다.

        Antigravity의 executionNum은 턴마다 0부터 다시 세므로, 남겨 두면 다음 턴의 첫 종료가
        지난 턴의 것과 겹쳐 검증 없이 통과합니다. 재개 횟수는 그대로 누적합니다.
        """
        with self.db:
            self.db.execute("UPDATE sessions SET turn_open=1, last_event=NULL WHERE key=?", (session_key,))

    def remember(self, session_key: str, signature: str):
        """턴을 시작할 때의 작업 상태입니다. 그대로 끝나면 이번 턴은 작업을 건드리지 않은 것입니다."""
        with self.db:
            self.db.execute("UPDATE sessions SET signature=? WHERE key=?", (signature, session_key))

    def pause(self, session_key: str, reason: str):
        if not reason.strip():
            raise ValueError("중단 이유가 필요합니다.")
        with self.db:
            cursor = self.db.execute("UPDATE sessions SET paused=1, reason=? WHERE key=?", (reason[:500], session_key))
            if cursor.rowcount != 1:
                raise ValueError("연결된 작업이 없습니다.")

    def resume(self, session_key: str):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            existing = self.get(session_key)
            if existing is None:
                raise ValueError("연결된 작업이 없습니다.")
            if not existing["paused"]:
                return
            if self.db.execute("SELECT 1 FROM sessions WHERE task_id=? AND key<>? AND paused=0",
                               (existing["task_id"], session_key)).fetchone():
                raise ValueError("다른 세션에 연결된 작업입니다. 현재 연결을 확인한 뒤 attach로 선택하세요.")
            self.db.execute("UPDATE sessions SET paused=0, retries=0, last_event=NULL, reason='', turn_open=1, signature=NULL WHERE key=?", (session_key,))

    def nudge(self, session_key: str, event_id: str, budget: int = DEFAULT_RESUMES, signature: str | None = None) -> bool:
        # 중복 이벤트와 동시에 도착한 종료 요청도 한 번만 처리합니다.
        if type(budget) is not int or not 1 <= budget <= MAX_RESUMES:
            raise ValueError("자동 재개 예산이 올바르지 않습니다.")
        with self.db:
            cursor = self.db.execute("""UPDATE sessions SET retries=retries+1, last_event=?, turn_open=1, signature=?
                WHERE key=? AND paused=0 AND retries<? AND (last_event IS NULL OR last_event<>?)""",
                                     (event_id, signature, session_key, budget, event_id))
            return cursor.rowcount == 1
