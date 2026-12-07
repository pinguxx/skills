from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from validate_skills import validate_skills


class ValidateSkillsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repository = Path(self.temp_dir.name)
        self.skills_dir = self.repository / "skills"
        self.skill_dir = self.skills_dir / "example-skill"
        self.skill_dir.mkdir(parents=True)
        self.write_skill(
            "---\n"
            "name: example-skill\n"
            'description: "A useful example skill description."\n'
            "---\n\n"
            "See [the template](assets/template.txt).\n"
        )
        (self.skill_dir / "assets").mkdir()
        (self.skill_dir / "assets" / "template.txt").write_text("template", encoding="utf-8")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def write_skill(self, text: str) -> None:
        (self.skill_dir / "SKILL.md").write_text(text, encoding="utf-8")

    def errors(self) -> list[str]:
        errors, count = validate_skills(self.skills_dir)
        self.assertEqual(count, 1)
        return errors

    def test_accepts_valid_metadata_and_existing_local_links(self) -> None:
        self.assertEqual(self.errors(), [])

    def test_rejects_malformed_yaml_frontmatter(self) -> None:
        self.write_skill(
            "---\nname: example-skill\ndescription: [not closed\n---\n"
        )
        self.assertTrue(any("invalid YAML frontmatter" in error for error in self.errors()))

    def test_rejects_name_that_does_not_match_directory(self) -> None:
        self.write_skill(
            "---\nname: another-skill\ndescription: A useful example skill.\n---\n"
        )
        self.assertTrue(any("!= directory" in error for error in self.errors()))

    def test_rejects_description_over_limit(self) -> None:
        self.write_skill(
            "---\nname: example-skill\ndescription: "
            + ("a" * 1025)
            + "\n---\n"
        )
        self.assertTrue(any("exceeds 1024 characters" in error for error in self.errors()))

    def test_rejects_missing_local_reference(self) -> None:
        self.write_skill(
            "---\nname: example-skill\ndescription: A useful example skill.\n---\n"
            "See [missing](assets/missing.txt).\n"
        )
        self.assertTrue(any("broken local reference" in error for error in self.errors()))

    def test_rejects_reference_that_escapes_repository(self) -> None:
        self.write_skill(
            "---\nname: example-skill\ndescription: A useful example skill.\n---\n"
            "See [outside](../../../outside.txt).\n"
        )
        self.assertTrue(any("escapes repository" in error for error in self.errors()))

    def test_rejects_machine_local_paths(self) -> None:
        self.write_skill(
            "---\nname: example-skill\ndescription: A useful example skill.\n---\n"
            "Do not use C:\\Users\\someone\\project.\n"
        )
        self.assertTrue(any("machine-local filesystem path" in error for error in self.errors()))

    def test_rejects_missing_skill_file(self) -> None:
        (self.skill_dir / "SKILL.md").unlink()
        self.assertTrue(any("missing SKILL.md" in error for error in self.errors()))


if __name__ == "__main__":
    unittest.main()
