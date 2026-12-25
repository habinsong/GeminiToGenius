"""변경 범위에서 약해지거나 사라진 시험과 글자만 비교하는 시험을 검토 신호로 알리는지 확인합니다."""

from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

from gtg.structure import review


class DriftTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.git("init", "-q")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                        "-C", str(self.root), *args], check=True, capture_output=True)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "base", "--allow-empty")

    def kinds(self, result):
        return [(f["kind"], f["symbol"]) for f in result["findings"]]

    def test_weakened_and_deleted_tests_are_review_signals(self):
        self.write("tests/test_a.py", "def test_a():\n    assert f() == 1\n    assert f() == 2\n")
        self.write("tests/test_b.py", "def test_b():\n    assert g() == 1\n")
        self.commit()
        self.write("tests/test_a.py", "def test_a():\n    assert f() == 1\n")
        (self.root / "tests/test_b.py").unlink()
        result = review(self.root)
        found = {f["path"]: f["detail"] for f in result["findings"] if f["kind"] == "weakened-test"}
        self.assertIn("2개에서 1개", found["tests/test_a.py"])
        self.assertIn("시험 파일을 지웠고", found["tests/test_b.py"])
        self.assertTrue(result["passed"], "정상적인 정리일 수 있으므로 막지 않습니다.")

    def test_moving_tests_to_another_file_is_not_weakening(self):
        body = "def test_b():\n    assert g() == 1\n"
        self.write("tests/test_a.py", "def test_a():\n    assert f() == 1\n\n\n" + body)
        self.write("tests/test_old.py", body)
        self.commit()
        self.write("tests/test_a.py", "def test_a():\n    assert f() == 1\n")
        self.write("tests/test_b.py", body + body.replace("test_b", "test_c"))
        (self.root / "tests/test_old.py").unlink()
        self.assertEqual(self.kinds(review(self.root)), [])

    def test_skip_marks_are_reported_even_when_assertions_grow(self):
        self.write("tests/test_a.py", "def test_a():\n    assert f() == 1\n")
        self.commit()
        self.write("tests/test_a.py", "@pytest.mark.skip\ndef test_a():\n    assert f() == 1\n    assert f() == 2\n")
        self.assertEqual(self.kinds(review(self.root)), [("weakened-test", None)])

    def test_tests_that_only_compare_source_text_are_reported(self):
        self.commit()
        self.write("tests/test_text.py", """\
            from pathlib import Path


            def test_uses_retry():
                assert "retry(" in Path("app.py").read_text()


            def test_behaviour():
                source = Path("app.py").read_text()
                assert run(source) == 3


            def test_document():
                assert "설치" in Path("README.md").read_text()
            """)
        self.assertEqual(self.kinds(review(self.root)), [("source-text-test", "test_uses_retry")])

    def test_baseline_text_is_read_in_one_process_with_unusual_names(self):
        from unittest import mock
        from gtg import changes

        for index in range(12):
            self.write(f"src/한글 이름 {index}.py", f"value = {index}\n")
        self.write("src/big.py", "x = 1\n" * 200_000)
        self.commit()
        for index in range(12):
            self.write(f"src/한글 이름 {index}.py", f"value = {index}\nother = {index}\n")
        self.write("src/big.py", "x = 2\n")
        with mock.patch.object(changes.subprocess, "run", wraps=subprocess.run) as run:
            scope = changes.collect(self.root, None, [])
        self.assertLessEqual(run.call_count, 7, "파일마다 git을 부르면 큰 변경에서 느려집니다.")
        by_name = {f["path"]: f for f in scope["files"]}
        self.assertEqual(by_name["src/한글 이름 3.py"]["before"], "value = 3\n")
        self.assertEqual(by_name["src/한글 이름 3.py"]["added"], {2})
        self.assertIsNone(by_name["src/big.py"]["before"])


if __name__ == "__main__":
    unittest.main()
