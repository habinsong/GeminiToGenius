"""이어 쓴 셸 명령에서 출력의 성격과 실행 여부를 가려내는지 확인합니다."""

import unittest

from gtg.reminders import CODE
from gtg.shell_commands import effect, exit_is_trusted, output_kind


class OutputKindTests(unittest.TestCase):
    def check(self, expected, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(output_kind(command), expected)

    def test_builds_and_tests_are_recognized_inside_compound_commands(self):
        self.check("build", "pytest -q", "cd app && npm test", "CI=1 npm run build 2>&1",
                   "PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests",
                   "timeout 600 cargo test", "./gradlew build", "export A=1; make -j4", "go vet ./...",
                   "cd app && pytest 2>&1 | tail -80; echo \"exit $?\"", "set -o pipefail; npm test | tee out.log",
                   "uv run pytest -x", "(cd web && npm run build)", "pytest | grep -v ok | head -50")

    def test_commands_that_show_file_bodies_are_views(self):
        self.check("view", "cat big.log", "cat notes.txt && pytest", "sed -n 1,80p a.py", "git diff", "git -C x show HEAD",
                   "git --no-pager diff --stat", "git log -p", "jq . data.json", "find . | xargs cat", "find . | xargs -0 sed -n 1p",
                   "echo $(cat a.py)", "LC_ALL=C sort x; head -5 y", "curl -s u | python3 x.py && cat y")

    def test_search_listing_and_programs_are_other(self):
        self.check("other", "rg error .", "git log", "npm view react", "python3 script.py", "ls -R", "curl -s u | jq .",
                   "pytest && python3 report.py", "docker logs web | tail -5000")

    def test_commands_without_output_of_interest(self):
        self.check(None, "cd src", "echo pytest", "", "export A=1")

    def test_powershell_commands_follow_the_same_rules(self):
        self.check("build", "py -3 -m pytest -q", "py -3.13 -X utf8 -m unittest", "npm.cmd test", r".\gradlew.bat build",
                   r"& 'C:\Program Files\Python313\python.exe' -m pytest", "npm test 2>&1 | Select-Object -Last 40",
                   "$env:CI='1'; npm test", "$result = npm test; $result | Select-String fail", "Set-Location web; npm run build",
                   r"C:\repo\.venv\Scripts\python.exe -m pytest | Out-String")
        self.check("view", "Get-Content app.py", "gc app.py -Tail 20", "type app.py", "Get-ChildItem *.py | ForEach-Object { Get-Content $_ }",
                   r"& 'C:\Program Files\Git\cmd\git.exe' diff")
        self.check("other", "Get-ChildItem -Recurse", "dir /s", "Select-String TODO *.py", r".\test.cmd", "./test.sh", "echo.exe-like")
        self.check(None, "Write-Host pytest", "$env:A='1'", "Set-Location src")

    def test_heredoc_bodies_are_not_commands(self):
        self.check("other", "python3 - <<'EOF'\nimport os\ncat = 1\nEOF")
        self.check("build", "cd a && pytest <<EOF\ncat x\nEOF\n")


class ExitTests(unittest.TestCase):
    def test_zero_is_trusted_only_when_every_stage_must_succeed(self):
        for command in ("pytest", "cd a && pytest -q 2>&1", "A=1 make", "set -e; make", "pytest;"):
            self.assertTrue(exit_is_trusted(command), command)
        for command in ("pytest | tail", "pytest; echo done", "pytest || true", "pytest\necho done", "make & wait"):
            self.assertFalse(exit_is_trusted(command), command)
        self.assertTrue(exit_is_trusted("set -o pipefail; pytest | tail"))
        self.assertFalse(exit_is_trusted("set -o pipefail; pytest || true"))


class EffectTests(unittest.TestCase):
    def test_reading_and_file_management_run_nothing(self):
        for command in ("ls -la", "cat a.py", "rg TODO . | head", "git status 2>&1", "sed -n 1,20p a.py", "git commit -m x",
                        "mkdir -p a && cp b c", "npm install", "echo hi > notes.txt"):
            self.assertIsNone(effect(command, CODE), command)

    def test_powershell_effects(self):
        for command in ("Get-ChildItem", "Get-Content a.py", "Copy-Item a.py b.py", "Remove-Item out -Recurse", "git.exe status",
                        "Test-Path a.py; Write-Host done", "Set-Content notes.txt 'hi'"):
            self.assertIsNone(effect(command, CODE), command)
        for command in ("Set-Content a.py 'x = 1'", "(Get-Content a.py) -replace 'x','y' | Set-Content a.py",
                        "@'\nimport os\nprint(1)\n'@ | Set-Content a.py", "$text = Get-Content a.py; $text -replace 'x','y' | Out-File a.py",
                        "[System.IO.File]::WriteAllText('a.py', 'x = 1')"):
            self.assertEqual(effect(command, CODE), "edit", command)
        for command in ("Set-Content a.py 'x'; py -3 a.py", r".\run.ps1", r"& '.\my tool.exe'", "./test.sh", r".\test.cmd"):
            self.assertEqual(effect(command, CODE), "run", command)

    def test_running_code_is_a_run(self):
        for command in ("pytest", "python3 app.py", "cd x && make", "cat > a.py <<'E'\nprint(1)\nE\npython3 a.py",
                        "sed -i s/a/b/ f.py && pytest", "./run.sh", "python3 - <<'E'\nimport app\nE"):
            self.assertEqual(effect(command, CODE), "run", command)

    def test_writing_code_through_the_shell_is_an_edit(self):
        for command in ("sed -i s/a/b/ f.py", "sed -i '' -e 's/a/b/' src/f.ts", "cat > a.py <<'E'\nimport os\nE",
                        "cat x | tee src/a.go", "perl -pi -e 's/a/b/' a.rb", "printf x >> a.js"):
            self.assertEqual(effect(command, CODE), "edit", command)


if __name__ == "__main__":
    unittest.main()
