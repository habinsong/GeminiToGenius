"""등록된 명령을 직접 실행하여 현재 파일 상태에 대한 증거를 만듭니다."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from .coverage import collector, executed_watch
from .watch import fingerprint
from .output import bound, compact, open_log
from .store import Store
from .checkpoints import latest as latest_checkpoint
from .code_contract import dependencies, summarize as summarize_code_contract
from .vacuity import nothing_ran


class CommandCancelled(KeyboardInterrupt):
    def __init__(self, signum: int):
        self.signum = signum
        super().__init__(f"signal {signum}")


@contextmanager
def cancellation_signals():
    """자체 CLI의 검증 실행에만 설치하며 호출자의 신호 처리를 복원합니다."""
    def cancel(signum, frame):
        raise CommandCancelled(signum)

    previous = signal.signal(signal.SIGTERM, cancel)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def group_alive(process: subprocess.Popen) -> bool:
    if os.name != "posix":
        return process.poll() is None
    try:
        os.killpg(process.pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # 재사용된 PID가 다른 사용자의 프로세스를 가리킵니다. 우리가 만든 그룹이 아닙니다.
        return False
    return True


def terminate(process: subprocess.Popen):
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            # 남의 프로세스 그룹은 종료하지 않습니다.
            pass
    else:
        process.kill()
    process.wait()


def execute(store: Store, task_id: str, check_id: str) -> dict:
    task = store.task(task_id)
    checks = {check["id"]: check for check in task["spec"]["checks"]}
    if check_id not in checks:
        raise ValueError("등록되지 않은 검사입니다.")
    check = checks[check_id]
    workspace = Path(task["workspace"])
    before = fingerprint(workspace, check["watch"])
    run_id = store.begin(task_id, check_id)
    started = time.monotonic()
    process = None
    log = None
    result = {"status": "error", "returncode": None, "before": before, "after": None,
              "coverage_observed": False, "executed_watch": None, "unexecuted_watch": None,
              "unobservable_watch": None}
    try:
        prerequisites = dependencies(task["spec"], check_id)
        if prerequisites:
            states = {item["id"]: item["status"] for item in status(store, task_id)["checks"]}
            blocked = [name for name in prerequisites if states[name] != "passed"]
            if blocked:
                result.update(status="blocked", blocked_by=blocked)
                return result
            prior = store.latest(task_id)
            result["prerequisite_runs"] = {name: prior[name]["run_id"] for name in prerequisites}
        with collector() as session:
            # 상태 DB에는 원문을 두지 않습니다. 검사별 마지막 출력만 비공개 로그에 남깁니다.
            descriptor, log = open_log(store.path.parent / "logs", f"{task_id}-{check_id}")
            try:
                process = subprocess.Popen(check["argv"], cwd=workspace, stdin=subprocess.DEVNULL,
                                           stdout=descriptor, stderr=descriptor, env=session.environment(),
                                           start_new_session=os.name == "posix",
                                           # 실행 잠금을 물려줍니다. 소유자가 죽어도 검사가 살아 있으면 드러납니다.
                                           pass_fds=store.inherited(run_id))
            finally:
                os.close(descriptor)
            store.attach_process(run_id, process.pid)
            try:
                code = process.wait(timeout=check.get("timeout_seconds", 120))
            except subprocess.TimeoutExpired:
                terminate(process)
                result.update(status="timeout", returncode=process.returncode)
            else:
                result.update(status="passed" if code == 0 else "failed", returncode=code)
                if code == 0 and group_alive(process):
                    result["status"] = "background_processes"
            after = fingerprint(workspace, check["watch"])
            result["after"] = after
            if result["status"] == "passed" and before != after:
                result["status"] = "changed_during_check"
            if result["status"] == "passed" and nothing_ran(check["argv"], bound(log)):
                result["status"] = "no_tests"
            # Python 실행을 하나도 관찰하지 못하면 미실행을 주장하지 않습니다.
            if session.observed():
                ran, missed, opaque = executed_watch(workspace, check["watch"], session.files())
                result.update(coverage_observed=True, executed_watch=ran, unexecuted_watch=missed,
                              unobservable_watch=opaque)
    except KeyboardInterrupt:
        if process is not None:
            terminate(process)
        result["status"] = "interrupted"
        raise
    except (OSError, ValueError) as error:
        result.update(status="error", error_type=type(error).__name__)
    finally:
        if process is not None and group_alive(process):
            terminate(process)
        result["duration_seconds"] = round(time.monotonic() - started, 6)
        store.finish(run_id, result)
        if log is not None:
            show(check_id, result, log)
    return result


def show(check_id: str, result: dict, log: Path):
    """호스트에는 판단에 필요한 부분만 보내고 전체 로그 위치를 알립니다."""
    try:
        text = compact(bound(log), result["status"] == "passed")
    except OSError:
        return
    result["log"] = str(log)
    print(f"[{check_id}] {result['status']} (종료 코드 {result['returncode']})", file=sys.stderr)
    if text:
        print(text, file=sys.stderr)
    print(f"전체 출력: {log}", file=sys.stderr, flush=True)


def status(store: Store, task_id: str, known: dict | None = None) -> dict:
    """known을 주면 이 조회에서 읽은 파일 내용의 지문을 호출자가 이어 씁니다."""
    task = store.task(task_id)
    latest = store.latest(task_id)
    checks = []
    # 이 조회 안에서만 공유합니다. 다음 조회는 실제 내용을 다시 읽습니다.
    fingerprints, known = {}, {} if known is None else known
    for check in task["spec"]["checks"]:
        run = latest.get(check["id"])
        state = "pending"
        if run:
            state = "running" if run["running"] else run["result"]["status"]
            if state == "passed":
                watched = tuple(sorted(set(check["watch"])))
                if watched not in fingerprints:
                    try:
                        fingerprints[watched] = fingerprint(Path(task["workspace"]), list(watched), known)
                    except (OSError, ValueError):
                        fingerprints[watched] = None
                if fingerprints[watched] is None or fingerprints[watched] != run["result"].get("after"):
                    state = "stale"
        # 통과한 검사에 대해서만 실행 관찰 결과를 전달합니다. 실패·미실행은 범위를 주장하지 않습니다.
        outcome = (run or {}).get("result") or {}
        passed = state == "passed"
        checks.append({"id": check["id"], "criterion": check["criterion"], "status": state,
                       "blocked_by": outcome.get("blocked_by") if not passed else None,
                       "executed_watch": outcome.get("executed_watch") if passed else None,
                       "unexecuted_watch": outcome.get("unexecuted_watch") if passed else None,
                       # 미실행 목록이 없을 때 그 이유를 밝힙니다. 범위를 좁히면 다시 얻을 수 있습니다.
                       "unobservable_watch": outcome.get("unobservable_watch") if passed else None})
    contract = summarize_code_contract(task["spec"], checks, latest)
    return {"task_id": task_id, "goal": task["spec"]["goal"], "spec": task["spec"], **contract,
            "verified": all(check["status"] == "passed" for check in checks), "checks": checks,
            "checkpoint": latest_checkpoint(store, task_id)}
