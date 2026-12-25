"""완료 주장을 실행 증거에 묶고, 상태 DB 없이 다시 실행해 같은 결과가 나오는지 확인합니다.

증명서는 주장을 대신하지 않습니다. `replay`가 현재 파일에서 명령을 다시 실행한 결과만 근거입니다.
판정은 세 값입니다. 재현했고 확인 범위도 완전하면 `pass`, 재현이 깨지면 `invalid`,
재현했지만 확인하지 못한 범위가 남으면 `inconclusive`입니다. 미확정을 통과로 바꾸지 않습니다.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from .runner import group_alive, status, terminate
from .spec import relative, sensitive
from .store import Store
from .code_contract import dependencies
from .output import KEEP_BYTES
from .vacuity import nothing_ran

# 본문 필드가 늘어난 버전입니다. 이전 버전은 digest 계산이 달라 그대로 읽지 않습니다.
SCHEMA = 3
BODY = ("schema_version", "task_id", "goal", "workspace", "verified", "checks",
        "unverified_scope", "coverage_complete", "unobservable_scope", "created")


def canonical(document: dict) -> bytes:
    body = {name: document[name] for name in BODY}
    return json.dumps(body, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")


def digest(document: dict) -> str:
    try:
        return hashlib.sha256(canonical(document)).hexdigest()
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("증명서 본문 형식이 올바르지 않습니다.") from error


def build(store: Store, task_id: str) -> dict:
    """현재 상태를 그대로 옮깁니다. 통과하지 않은 검사를 통과로 바꾸지 않습니다."""
    task = store.task(task_id)
    report = status(store, task_id)
    latest = store.latest(task_id)
    states = {check["id"]: check["status"] for check in report["checks"]}
    checks = []
    ran_anywhere, missed_anywhere, opaque_anywhere = set(), set(), set()
    complete = True
    for check in task["spec"]["checks"]:
        result = (latest.get(check["id"]) or {}).get("result") or {}
        state = states[check["id"]]
        passed = state == "passed"
        missed = result.get("unexecuted_watch") if passed else None
        if passed:
            ran_anywhere.update(result.get("executed_watch") or [])
            missed_anywhere.update(missed or [])
            # 관찰하지 못했거나 범위를 다 세지 못한 검사가 있으면 미검증 목록은 하한일 뿐입니다.
            if missed is None:
                complete = False
                opaque_anywhere.update(result.get("unobservable_watch") or [])
        checks.append({"id": check["id"], "criterion": check["criterion"], "argv": list(check["argv"]),
                       "watch": sorted(set(check["watch"])), "timeout_seconds": check.get("timeout_seconds", 120),
                       "status": state, "returncode": result.get("returncode"),
                       "depends_on": dependencies(task["spec"], check["id"]),
                       "requirements": [item for item in task["spec"].get("code_contract", {}).get("requirements", [])
                                        if check["id"] in item["checks"]],
                       # 통과한 실행의 증거만 남깁니다. 실패·미실행에는 지문을 붙이지 않습니다.
                       "evidence_fingerprint": result.get("after") if passed else None,
                       "coverage_observed": bool(result.get("coverage_observed")) if passed else False,
                       "unexecuted_watch": missed})
    document = {"schema_version": SCHEMA, "task_id": task_id, "goal": task["spec"]["goal"],
                "workspace": task["workspace"], "verified": report["verified"], "checks": checks,
                # 어떤 검사도 실행하지 않은 검증 대상입니다. 이 증명서가 확인하지 못한 범위입니다.
                "unverified_scope": sorted(missed_anywhere - ran_anywhere),
                # 거짓이면 빈 `unverified_scope`를 전부 검증했다는 뜻으로 읽지 않습니다.
                "coverage_complete": complete,
                # 미검증 범위를 세지 못하게 만든 파일의 표본입니다. 비어 있으면 이유가 범위 크기입니다.
                "unobservable_scope": sorted(opaque_anywhere),
                "created": round(time.time(), 3)}
    return {**document, "digest": digest(document)}


def validated(document: dict) -> list[dict]:
    if not isinstance(document, dict) or document.get("schema_version") != SCHEMA:
        raise ValueError(f"schema_version {SCHEMA} 증명서가 필요합니다. 이전 버전은 certify로 다시 만드세요.")
    if digest(document) != document.get("digest"):
        raise ValueError("증명서 본문과 digest가 일치하지 않습니다.")
    checks = document["checks"]
    if not isinstance(checks, list) or not checks:
        raise ValueError("증명서에 검사가 없습니다.")
    seen = set()
    for check in checks:
        name = check.get("id")
        depends = check.get("depends_on", [])
        if (not isinstance(name, str) or not name or name in seen or not isinstance(depends, list)
                or any(not isinstance(item, str) or item not in seen for item in depends)):
            raise ValueError("증명서 검사와 선행 검사 순서가 올바르지 않습니다.")
        seen.add(name)
        argv = check.get("argv")
        if not isinstance(argv, list) or not argv or any(not isinstance(arg, str) or "\0" in arg for arg in argv):
            raise ValueError("증명서의 검증 명령이 올바르지 않습니다.")
        if any(sensitive(Path(arg)) for arg in argv):
            raise ValueError("민감 경로를 포함한 명령은 재실행하지 않습니다.")
        for name in check.get("watch") or []:
            relative(name)
    return checks


def run(check: dict, workspace: Path) -> dict:
    # 출력은 시험이 실제로 돌았는지 확인한 뒤 버립니다.
    with tempfile.TemporaryFile() as output:
        return reproduce(check, workspace, output)


def reproduce(check: dict, workspace: Path, output) -> dict:
    from .watch import fingerprint

    outcome = {"id": check["id"], "criterion": check["criterion"], "reconstructed": False, "reason": None,
               "returncode": None, "fingerprint": None}
    process = None
    try:
        before = fingerprint(workspace, list(check["watch"]))
        process = subprocess.Popen(check["argv"], cwd=workspace, stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=output,
                                   start_new_session=os.name == "posix",
                                   env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        process.wait(timeout=check.get("timeout_seconds", 120))
        if process.returncode == 0 and group_alive(process):
            outcome["reason"] = "background_processes"
            return outcome
    except subprocess.TimeoutExpired:
        outcome["reason"] = "timeout"
        return outcome
    except (OSError, ValueError):
        outcome["reason"] = "error"
        return outcome
    finally:
        if process is not None and group_alive(process):
            terminate(process)
    outcome["returncode"] = process.returncode
    if process.returncode != 0:
        outcome["reason"] = "returncode"
        return outcome
    # 요약 줄은 끝에 있습니다. 시험을 하나도 실행하지 않은 재실행은 재현이 아닙니다.
    output.seek(max(0, os.fstat(output.fileno()).st_size - KEEP_BYTES))
    if nothing_ran(check["argv"], output.read().decode("utf-8", errors="replace")):
        outcome["reason"] = "no_tests"
        return outcome
    try:
        outcome["fingerprint"] = fingerprint(workspace, list(check["watch"]))
    except (OSError, ValueError):
        outcome["reason"] = "error"
        return outcome
    if before != outcome["fingerprint"]:
        outcome["reason"] = "changed_during_check"
        return outcome
    if check.get("evidence_fingerprint") != outcome["fingerprint"]:
        outcome["reason"] = "fingerprint"
        return outcome
    outcome["reconstructed"] = True
    return outcome


def replay(document: dict, workspace: Path, *, trust_commands: bool = False) -> dict:
    """증명서만 읽어 다시 실행합니다. 상태 DB를 읽지도 만들지도 않습니다."""
    checks = validated(document)
    workspace = Path(workspace).resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("작업공간 폴더가 필요합니다.")
    matches = str(workspace) == document["workspace"]
    if not matches and not trust_commands:
        raise ValueError("증명서에 기록된 작업공간과 다릅니다. 명령을 신뢰할 때만 --trust-commands로 실행하세요.")
    outcomes, completed = [], {}
    for check in checks:
        if any(not completed[name] for name in check.get("depends_on", [])):
            outcome = {"id": check["id"], "criterion": check["criterion"], "reconstructed": False,
                       "reason": "prerequisite", "returncode": None, "fingerprint": None}
        else:
            outcome = run(check, workspace)
        completed[check["id"]] = outcome["reconstructed"]
        outcomes.append(outcome)
    claimed = bool(document["verified"])
    reconstructed = claimed and all(item["reconstructed"] for item in outcomes)
    complete = bool(document.get("coverage_complete"))
    return {"task_id": document["task_id"], "goal": document["goal"], "workspace": str(workspace),
            "workspace_matches": matches, "claimed_verified": claimed,
            "reconstructed": reconstructed,
            # 재현했더라도 확인하지 못한 범위가 남으면 통과라고 말하지 않습니다.
            "verdict": "pass" if reconstructed and complete else "invalid" if not reconstructed else "inconclusive",
            # 재현에 성공해도 이 목록의 파일은 어떤 검사도 실행하지 않았습니다.
            "unverified_scope": list(document.get("unverified_scope") or []),
            "coverage_complete": complete,
            "unobservable_scope": list(document.get("unobservable_scope") or []),
            "checks": outcomes}
