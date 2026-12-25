"""변경 범위의 시험이 약해졌는지 기준 리비전과 비교합니다. 판정이 아니라 사람이나 검토자가 볼 신호입니다.

도구 호출마다 보는 tamper와 달리 셸 편집, 파일 삭제, 여러 번에 나눈 수정까지 한 번에 드러납니다.
"""

from __future__ import annotations

import ast
from pathlib import PurePosixPath

from .tamper import asserts, compare, is_test


READERS = frozenset({"read_text", "read_bytes", "read", "readlines", "open", "Path", "resolve", "joinpath", "with_name"})
ASSERTING = frozenset({"assertIn", "assertNotIn", "assertRegex", "assertNotRegex", "assertTrue", "assertFalse",
                       "assertEqual", "assertNotEqual", "len", "count", "find", "index", "splitlines", "split",
                       "strip", "lower", "search", "match", "findall", "subTest", "join", "str"})


def weakened_tests(files: list[dict], deleted: list[dict]) -> list[dict]:
    """건너뛰기가 늘거나 단언이 줄거나 시험 파일이 사라진 곳입니다.

    시험을 옮기거나 파일을 나눈 정리에서는 전체 단언 수가 줄지 않으므로 단언 감소와 삭제는 알리지 않습니다.
    """
    tests = [f for f in files if is_test(f["path"])]
    gone = [d for d in deleted if is_test(d["path"]) and d["before"] is not None]
    before = sum(asserts(f["before"] or "") for f in tests) + sum(asserts(d["before"]) for d in gone)
    fewer = sum(asserts(f["after"]) for f in tests) < before
    found = []
    for file in tests:
        change = compare(file["path"], file["before"], file["after"]) if file["before"] is not None else None
        if change and (fewer or "단언이" not in change):
            found.append({"path": file["path"], "detail": change})
    if fewer:
        found += [{"path": d["path"], "detail": f"시험 파일을 지웠고 단언 {asserts(d['before'])}개가 함께 사라졌습니다"}
                  for d in gone if asserts(d["before"])]
    return found


def source_text_tests(text: str, code_suffixes: set[str]) -> list[tuple[str, int, int]]:
    """코드 파일을 문자열로 읽어 단언만 하는 Python 시험의 이름과 줄 범위입니다. 동작은 확인하지 않습니다."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    return [(node.name, node.lineno, node.end_lineno or node.lineno) for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")
            and only_reads_source(node, code_suffixes)]


def only_reads_source(node: ast.AST, code_suffixes: set[str]) -> bool:
    called, asserted, reads_code = set(), False, False
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            called.add(child.func.attr if isinstance(child.func, ast.Attribute) else getattr(child.func, "id", "?"))
        elif isinstance(child, ast.Assert):
            asserted = True
        elif isinstance(child, ast.Constant) and isinstance(child.value, str):
            reads_code = reads_code or ("\n" not in child.value and PurePosixPath(child.value).suffix in code_suffixes)
    asserted = asserted or any(name.startswith("assert") for name in called)
    return reads_code and asserted and bool(called & READERS) and called <= READERS | ASSERTING
