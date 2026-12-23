"""플러그인에 담는 하위 에이전트가 공식 형식과 읽기 전용 도구만 쓰는지 확인합니다."""

import json
from pathlib import Path
import re
import tempfile
import unittest

from gtg.package import build


ROOT = Path(__file__).resolve().parents[1]
# 공식 훅·하위 에이전트 문서의 도구 이름입니다(2026-12-23 확인). 잘못 적은 이름은 하위 에이전트를
# 멈추게 할 수 있다고 안내되어 있습니다. https://antigravity.google/docs/subagents
TOOLS = {"read_file", "write_file", "edit_file", "search_web", "run_command", "manage_task", "schedule",
         "call_mcp_tool", "list_resources", "read_resource", "invoke_subagent", "define_subagent",
         "send_message", "manage_subagents", "ask_question", "generate_image"}


class SubagentTests(unittest.TestCase):
    def frontmatter(self, path: Path) -> dict:
        header = path.read_text(encoding="utf-8").split("---\n")[1]
        fields = dict(re.findall(r"(?m)^(\w+): (.+)$", header))
        fields["tools"] = re.findall(r"(?m)^  - (\S+)$", header)
        return fields

    def test_shipped_reviewer_cannot_edit_files_through_file_tools(self):
        for path in sorted((ROOT / "profile/subagents").glob("*.md")):
            with self.subTest(path=path.name):
                fields = self.frontmatter(path)
                self.assertEqual(fields["name"], path.stem)
                self.assertTrue(fields["description"])
                self.assertEqual(set(fields["tools"]) - TOOLS, set(), "문서에 없는 도구 이름")
                self.assertFalse({"write_file", "edit_file"} & set(fields["tools"]))
                self.assertIn("send_message", fields["tools"], "결과를 부모에게 보내야 합니다.")

    def test_only_antigravity_packages_carry_the_agent_and_manifest_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "plugin"
            build(ROOT, target, target, "antigravity")
            self.assertTrue((target / "agents/gtg-reviewer.md").is_file())
            manifest = json.loads((target / "plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["version"], (ROOT / "VERSION").read_text(encoding="utf-8").strip())
            other = Path(temporary) / "extension"
            build(ROOT, other, other, "gemini-cli")
            self.assertFalse((other / "agents").exists())


if __name__ == "__main__":
    unittest.main()
