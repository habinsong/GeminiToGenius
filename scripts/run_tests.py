#!/usr/bin/env python3
"""시험을 독립 프로세스로 나눠 동시에 실행합니다. 순차 실행과 같은 시험을 돌리고 개수도 대조합니다.

사용: python3 scripts/run_tests.py [--workers N] [--slowest N] [모듈 이름 ...]

먼저 별도 프로세스에서 unittest로 시험을 찾아 TestCase 클래스별로 묶고, 클래스마다 새 프로세스를
띄웁니다. 찾은 시험과 실제로 실행한 시험의 수가 다르면 실패로 끝납니다.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
# 이름, 시험을 실행할 작업 폴더, 시험을 찾을 폴더입니다.
SUITES = (("tests", ROOT, "tests"),
          ("ai-smell-meter", ROOT / "vendor/ai-smell-meter", "tests"),
          ("k-fable-md", ROOT / "vendor/k-fable-md", "scripts/tests"),
          ("k-fable-md/scripts", ROOT / "vendor/k-fable-md/scripts", "tests"))
RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)
TIMEOUT = 600
LIST = """
import json, sys, unittest
found = {}
def walk(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            walk(item)
        elif type(item).__name__ != "_FailedTest":
            name = type(item).__module__ + "." + type(item).__qualname__
            found[name] = found.get(name, 0) + 1
loader = unittest.TestLoader()
walk(loader.discover(sys.argv[1]))
print("\\n" + json.dumps({"found": found, "errors": loader.errors}))
"""


def python(folder: Path, start: str, *arguments: str) -> subprocess.CompletedProcess:
    path = os.pathsep.join(filter(None, [str(folder / start), str(folder), os.environ.get("PYTHONPATH", "")]))
    # 시험의 출력만 UTF-8로 고정합니다. 시험이 띄우는 제품 프로세스에는 이어지지 않아 기본 인코딩의 결함이 드러납니다.
    return subprocess.run([sys.executable, "-B", "-X", "utf8", *arguments], cwd=folder, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=TIMEOUT,
                          env={**os.environ, "PYTHONPATH": path, "PYTHONDONTWRITEBYTECODE": "1"})


def find(suite: tuple) -> tuple[list[tuple], list[str]]:
    """클래스별 실행 목록과, 불러오지 못한 모듈의 오류입니다."""
    name, folder, start = suite
    process = python(folder, start, "-c", LIST, start)
    if process.returncode:
        raise SystemExit(f"{name}: 시험을 찾지 못했습니다.\n{process.stderr[-4000:]}")
    listed = json.loads(process.stdout.splitlines()[-1])
    return ([(name, folder, start, case, count) for case, count in listed["found"].items()],
            [f"{name}: {error}" for error in listed["errors"]])


def execute(job: tuple) -> dict:
    name, folder, start, case, expected = job
    started = time.monotonic()
    try:
        process = python(folder, start, "-m", "unittest", case)
        ran = [int(value) for value in RAN.findall(process.stderr)][-1:] or [0]
        failed, output = process.returncode != 0 or ran[0] != expected, process.stderr
    except subprocess.TimeoutExpired:
        ran, failed, output = [0], True, f"{TIMEOUT}초 안에 끝나지 않았습니다."
    return {"name": f"{name}: {case}", "expected": expected, "ran": ran[0], "failed": failed,
            "seconds": time.monotonic() - started, "output": output}


def report(results: list[dict], errors: list[str], slowest: int, seconds: float) -> int:
    """느린 묶음과 실패를 보여 주고 종료 코드를 돌려줍니다."""
    for result in sorted(results, key=lambda item: -item["seconds"])[:slowest]:
        print(f"{result['seconds']:6.1f}초 {result['ran']:4d}개 {result['name']}")
    failed = [result for result in results if result["failed"]]
    for result in failed:
        print(f"\n실패 {result['name']} (예상 {result['expected']}개, 실행 {result['ran']}개)\n{result['output'][-4000:]}")
    for error in errors:
        print(f"\n불러오기 실패 {error}")
    print(f"시험 {sum(r['ran'] for r in results)}/{sum(r['expected'] for r in results)}개 실행, "
          f"묶음 {len(results)}개 중 실패 {len(failed)}개, 불러오기 실패 {len(errors)}개, {seconds:.1f}초")
    return int(bool(failed or errors) or not results)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modules", nargs="*", help="실행할 시험 모듈 이름입니다. 생략하면 전부 실행합니다.")
    parser.add_argument("--workers", type=int, default=max(2, min(8, (os.cpu_count() or 4) * 3 // 4)))
    parser.add_argument("--slowest", type=int, default=5)
    arguments = parser.parse_args()
    if arguments.workers < 1:
        parser.error("workers는 1 이상이어야 합니다.")
    started = time.monotonic()
    with ThreadPoolExecutor(arguments.workers) as pool:
        listed = list(pool.map(find, SUITES))
        jobs = [job for found, _ in listed for job in found]
        errors = [error for _, found in listed for error in found]
        wanted = {Path(name).stem for name in arguments.modules}
        unknown = wanted - {job[3].split(".")[0] for job in jobs}
        if unknown:
            parser.error("찾지 못한 시험 모듈입니다: " + ", ".join(sorted(unknown)))
        jobs = [job for job in jobs if not wanted or job[3].split(".")[0] in wanted]
        results = list(pool.map(execute, jobs))
    return report(results, errors, arguments.slowest, time.monotonic() - started)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
