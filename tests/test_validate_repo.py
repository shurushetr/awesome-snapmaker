"""Unit and negative security tests for `.github/scripts/validate_repo.py`."""

from __future__ import annotations

from pathlib import Path

import validate_repo


def test_validate_repository_passes_on_clean_repo(mini_repo: Path):
    errors = validate_repo.validate_repository(root=mini_repo)
    assert errors == []


def test_validate_data_yml_catches_duplicates_bad_urls_tags_and_relative_images(mini_repo: Path):
    (mini_repo / "data.yml").write_text(
        """project_info:
  title: Awesome Snapmaker List
  hero_image: images/Cropped_Lineup.jpg
allowed_tags:
  machine_type: [SM_2.0]
  machine_tool_type: [FDM]
  record_type: [MODS]
  official_flag: [OFFICIAL, UNOFFICIAL]
  difficulty: [BEGINNER]
  cost: [FREE]
  language: [EN]
records:
  - id: mod-1
    title: First
    description: '<img src="images/Cards_Files/a/1.jpg" />'
    original_link: http://www.example.com/item?utm_source=x
    author_link: snapmaker.com
    date_added: '2026-03-10'
    difficulty: IMPOSSIBLE
    tags:
      machine_type: [FAKE]
      machine_tool_type: [FDM]
      record_type: [MODS]
      official_flag: [UNOFFICIAL]
  - id: mod-1
    title: Second Dup
    original_link: https://example.com/item
    date_added: '2026-03-10'
    language: EN
    tags:
      machine_type: [SM_2.0]
      machine_tool_type: [FDM]
      record_type: [MODS]
      official_flag: [UNOFFICIAL]
""",
        encoding="utf-8",
    )
    errors = validate_repo.validate_data_yml(mini_repo)
    joined = "\n".join(errors)
    assert "hero_image uses relative path" in joined
    assert "duplicate id" in joined
    assert "duplicate normalized original_link" in joined
    assert "invalid author_link" in joined
    assert "relative 'images/' path" in joined
    assert "missing required 'language'" in joined
    assert "difficulty 'IMPOSSIBLE'" in joined
    assert "invalid tags.machine_type" in joined


def test_validate_locales_catches_parity_lorem_ipsum_and_xss(mini_repo: Path):
    (mini_repo / "locales" / "fr.yml").write_text(
        'ui_title: "Lorem ipsum dolor"\nui_subtitle: "<script>alert(1)</script>"\nextra_k: "x"\n',
        encoding="utf-8",
    )
    errors = validate_repo.validate_locales(mini_repo)
    joined = "\n".join(errors)
    assert "missing" in joined
    assert "extra key" in joined
    assert "Lorem ipsum" in joined
    assert "dangerous raw HTML/script markup" in joined


def test_validate_public_hygiene_catches_forbidden_files_paths_ips_and_trailers(mini_repo: Path):
    (mini_repo / "AGENTS.md").write_text("internal rules\n", encoding="utf-8")
    (mini_repo / ".agents").mkdir()
    (mini_repo / ".agents" / "note.md").write_text("hi\n", encoding="utf-8")

    home_leak = "/".join(["", "home", "devuser", "project"])
    ws_leak = "-".join(["dev", "workspaces"]) + "/repo"
    ip_leak = ".".join(["10", "20", "30", "40"])
    dom_leak = ".".join(["gitea", "local"])
    trailer_leak = "-".join(["BOT", "Session"]) + ": 12345"
    (mini_repo / "leak.txt").write_text(
        f"{home_leak}\n{ws_leak}\n{ip_leak}\n{dom_leak}\n{trailer_leak}\n",
        encoding="utf-8",
    )

    errors = validate_repo.validate_public_hygiene(mini_repo)
    joined = "\n".join(errors)
    assert "AGENTS.md" in joined
    assert ".agents" in joined
    assert "local home directory path" in joined
    assert "local agent workspace path" in joined
    assert "private RFC 1918 IPv4 address" in joined
    assert "private/internal domain suffix" in joined
    assert "internal automation trailer" in joined


def test_real_repo_passes_public_hygiene():
    repo_root = Path(__file__).resolve().parent.parent
    assert validate_repo.validate_public_hygiene(repo_root) == []
