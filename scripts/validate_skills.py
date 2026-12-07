#!/usr/bin/env python3
"""Validate skill metadata and local references in SKILL.md files."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
SKILL_PATH_RE = re.compile(r"(?<![\w./-])(?:assets|scripts)/[A-Za-z0-9._/-]+")
MACHINE_PATH_RE = re.compile(r"(?:/Users/|/home/|[A-Za-z]:[\\/]+Users[\\/])", re.IGNORECASE)
SKILL_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


def _local_link_paths(text: str) -> set[str]:
    references = set(SKILL_PATH_RE.findall(text))
    for match in MARKDOWN_LINK_RE.finditer(text):
        destination = match.group(1).strip()
        if destination.startswith("<") and ">" in destination:
            destination = destination[1 : destination.index(">")]
        else:
            destination = destination.split(maxsplit=1)[0]

        parsed = urlsplit(destination)
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        references.add(unquote(parsed.path))
    return references


def _validate_skill(skill_dir: Path, repository_root: Path) -> list[str]:
    skill_file = skill_dir / "SKILL.md"
    if not skill_file.is_file():
        return [f"{skill_file}: missing SKILL.md"]

    text = skill_file.read_text(encoding="utf-8")
    errors = []
    match = FRONTMATTER_RE.match(text)
    if not match:
        return [f"{skill_file}: missing or malformed YAML frontmatter"]

    try:
        metadata = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        return [f"{skill_file}: invalid YAML frontmatter: {exc}"]

    if not isinstance(metadata, dict):
        return [f"{skill_file}: frontmatter must be a YAML mapping"]

    name = metadata.get("name")
    if not isinstance(name, str) or not SKILL_NAME_RE.fullmatch(name):
        errors.append(f"{skill_file}: 'name' must be a lowercase kebab-case string")
    elif name != skill_dir.name:
        errors.append(f"{skill_file}: frontmatter name {name!r} != directory {skill_dir.name!r}")

    description = metadata.get("description")
    if not isinstance(description, str) or len(description.strip()) < 10:
        errors.append(f"{skill_file}: missing or too-short 'description' in frontmatter")
    elif len(description.strip()) > 1024:
        errors.append(
            f"{skill_file}: 'description' exceeds 1024 characters "
            f"({len(description.strip())})"
        )

    if MACHINE_PATH_RE.search(text):
        errors.append(f"{skill_file}: contains machine-local filesystem path")

    for reference in sorted(_local_link_paths(text)):
        target = (skill_dir / reference).resolve()
        try:
            target.relative_to(repository_root)
        except ValueError:
            errors.append(f"{skill_file}: local reference escapes repository: {reference}")
            continue
        if not target.exists():
            errors.append(f"{skill_file}: broken local reference: {reference}")

    return errors


def validate_skills(skills_dir: Path) -> tuple[list[str], int]:
    skills_dir = skills_dir.resolve()
    repository_root = skills_dir.parent
    skill_dirs = sorted(path for path in skills_dir.iterdir() if path.is_dir())
    errors = [
        error
        for skill_dir in skill_dirs
        for error in _validate_skill(skill_dir, repository_root)
    ]
    return errors, len(skill_dirs)


def main(argv: list[str]) -> int:
    skills_dir = Path(argv[0]) if argv else Path(__file__).resolve().parents[1] / "skills"
    if not skills_dir.is_dir():
        print(f"ERROR: skills directory not found: {skills_dir}", file=sys.stderr)
        return 2

    errors, count = validate_skills(skills_dir)
    if errors:
        print("\n".join(f"ERROR: {error}" for error in errors), file=sys.stderr)
        return 1

    print(f"OK: validated metadata and local references for {count} skills.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
