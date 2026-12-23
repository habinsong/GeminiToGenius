"""실제로 확인한 결함이 다시 생기지 않는지 본다."""
import contextlib
import io
import pathlib
import tempfile
import unittest
from unittest import mock

import _path  # noqa: F401
from ai_smell import cli
from ai_smell.fix import polish
from ai_smell.verify import verify
from test_cli import run


class FixerSafety(unittest.TestCase):
    def test_unmapped_korean_forms_stay(self):
        for t in ("이 기능은 가치를 더합니다.", "색은 깊이를 더할 수 있다.", "이것은 신호가 되나 보다.", "밀도가 높은 글이다.", "설정을 박아 두면 편하다.",
                  "두 값이 쌍을 이루고 있다.", "짝 항목을 확인한다."):
            self.assertEqual(polish(t).text, t)

    def test_english_grammar_survives(self):
        for t in ("This is an intricate tapestry of ideas.", "It unlocks value for users.",
                  "You will have the ability to edit."):
            self.assertEqual(polish(t).text, t)
        self.assertEqual(polish("It unlocks the potential of data.", tier="strong").text, "It uses the potential of data.")


class VerifyFacts(unittest.TestCase):
    def test_number_after_hangul(self):
        self.assertEqual(verify("총5개를 팔았다.", "총6개를 팔았다.").status, "FAIL")

    def test_url_followed_by_period(self):
        self.assertFalse(verify("주소는 https://a.example/x. 끝이다.", "주소는 https://a.example/x 이다.").urls_missing)


class InPlaceSafety(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.src = pathlib.Path(self.dir.name) / "a.md"

    def test_second_run_keeps_first_backup(self):
        first = "Certainly! The cache works. I hope this helps!\n"
        self.src.write_text(first, encoding="utf-8")
        run("polish", str(self.src), "--in-place")
        run("polish", str(self.src), "--in-place")
        self.assertEqual(pathlib.Path(str(self.src) + ".bak").read_text(encoding="utf-8"), first)

    def test_non_utf8_file_is_not_rewritten(self):
        raw = "Certainly! 안녕".encode("cp949")
        self.src.write_bytes(raw)
        self.assertEqual(run("polish", str(self.src), "--in-place").returncode, 2)
        self.assertEqual(self.src.read_bytes(), raw)

    def test_in_place_rejects_json(self):
        self.src.write_text("Certainly! Done.\n", encoding="utf-8")
        self.assertEqual(run("polish", str(self.src), "--in-place", "--format", "json").returncode, 2)

    def test_failed_verification_leaves_file_alone(self):
        self.src.write_text("Certainly! Done.\n", encoding="utf-8")
        args = cli.build_parser().parse_args(["polish", str(self.src), "--in-place"])
        with mock.patch.object(cli, "verify", return_value=mock.Mock(status="FAIL")), \
                mock.patch.object(cli.report, "render_polish_summary", return_value=""), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.cmd_polish(args), 1)
        self.assertEqual(self.src.read_text(encoding="utf-8"), "Certainly! Done.\n")
        self.assertFalse(pathlib.Path(str(self.src) + ".bak").exists())

    def test_front_matter_after_bom_is_protected(self):
        t = "\ufeff---\ntitle: a very robust tapestry\n---\n\nText.\n"
        self.assertIn("title: a very robust tapestry", polish(t).text)


if __name__ == "__main__":
    unittest.main()
