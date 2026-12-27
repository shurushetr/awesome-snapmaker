"""Unit and security tests for static generators and Cloudflare Pages builder."""

from __future__ import annotations

from pathlib import Path

import pytest

import build_site
import generate_i18n_status
import generate_localized_pages
import generate_og_tags
import generate_readme
import generate_record_pages


def test_generate_og_tags_escapes_html_and_is_idempotent(mini_repo: Path):
    (mini_repo / "data.yml").write_text(
        """project_info:
  title: 'Awesome "Snapmaker" <script>alert(1)</script> \\1'
  description: 'Desc with "quotes" & <tags>'
records:
  - id: r-1
    title: One
  - id: r-2
    title: Two
""",
        encoding="utf-8",
    )
    out1 = generate_og_tags.generate_og_tags(
        data_file=mini_repo / "data.yml", index_file=mini_repo / "index.html"
    )
    assert "<script>alert(1)</script>" not in out1
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out1
    assert "Currently tracking 2 awesome mods, tools, and guides." in out1

    # Second invocation must replace cleanly without duplicating OG comment markers.
    out2 = generate_og_tags.generate_og_tags(
        data_file=mini_repo / "data.yml", index_file=mini_repo / "index.html"
    )
    assert out2.count("<!-- Auto-Generated Open Graph Meta Tags -->") == 1


def test_generate_localized_pages_fixes_nested_tags_escapes_xss_and_sets_rtl(mini_repo: Path):
    (mini_repo / "locales" / "de.yml").write_text(
        """ui_title: 'Liste "DE" <script>xss()</script>'
ui_subtitle: 'Untertitel "Test" & mehr'
ui_filter_tips: 'Nur Klartext-Tipps ohne kaputte Tags.'
ui_search_placeholder: 'Suche "A" & <B>'
""",
        encoding="utf-8",
    )

    dist = mini_repo / "dist-out"
    generate_localized_pages.generate_pages(
        locales_dir=mini_repo / "locales",
        index_file=mini_repo / "index.html",
        dist_dir=dist,
    )

    de_html = (dist / "de" / "index.html").read_text(encoding="utf-8")
    assert '<html lang="de" dir="ltr">' in de_html
    assert "<title>Liste &quot;DE&quot; &lt;script&gt;xss()&lt;/script&gt;</title>" in de_html
    assert "3D Printing, Laser, CNC" not in de_html
    assert "<script>xss()</script>" not in de_html
    assert 'content="https://awesome-sm-list.xyz/de/"' in de_html
    assert 'href="../styles.css"' in de_html
    assert 'src="../app.js"' in de_html
    # Nested <strong>/<span> inside original ui_filter_tips must be completely replaced!
    assert '<span data-i18n="ui_filter_tips">Nur Klartext-Tipps ohne kaputte Tags.</span>' in de_html
    assert "Include" not in de_html
    assert "</strong>" not in de_html

    ar_html = (dist / "ar" / "index.html").read_text(encoding="utf-8")
    assert '<html lang="ar" dir="rtl">' in ar_html
    assert 'content="https://awesome-sm-list.xyz/ar/"' in ar_html


def test_generate_record_pages_security_and_absolute_og_image(mini_repo: Path):
    rid, html_out = generate_record_pages.render_record_page(
        {
            "id": "safe-mod-42",
            "title": 'Mod "X" <script>alert(1)</script>',
            "description": '<img src="images/Cards_Files/demo-card-1/1.jpg" /> Great mod!',
        }
    )
    assert rid == "safe-mod-42"
    assert "<script>alert(1)</script>" not in html_out
    assert (
        'content="https://awesome-sm-list.xyz/images/Cards_Files/demo-card-1/1.jpg"' in html_out
    )
    assert 'window.location.replace("/#safe-mod-42");' in html_out

    # Dangerous javascript: image src must fall back to DEFAULT_IMAGE.
    assert (
        generate_record_pages.extract_image('<img src="javascript:alert(1)" />')
        == generate_record_pages.DEFAULT_IMAGE
    )

    # Path traversal and JS breakout IDs must be rejected.
    for bad_id in ("../../etc", 'foo");alert(1);//', "UpperCase-1", "bad_underscore", ""):
        with pytest.raises(ValueError, match="Invalid record id"):
            generate_record_pages.render_record_page({"id": bad_id, "title": "Evil"})


def test_generate_readme_fixes_toc_slugs_and_urls(mini_repo: Path):
    assert generate_readme.github_slug("J1/J1s") == "j1j1s"
    assert generate_readme.github_slug("SM_2.0") == "sm_20"
    assert generate_readme.normalize_readme_url("snapmaker.com") == "https://snapmaker.com"
    assert generate_readme.normalize_readme_url("n/a") is None
    assert generate_readme.normalize_readme_url("javascript:alert(1)") is None

    (mini_repo / "data.yml").write_text(
        """project_info:
  title: Awesome Snapmaker List
  description: Curated list.
  author_name: Maintainers
  author_link: snapmaker.com
  site_url: https://awesome-sm-list.xyz
records:
  - id: r-1
    title: Scheme-less Entry
    original_link: forum.snapmaker.com/t/123
    author_name: Author A
    date_added: '2026-03-10'
    tags:
      machine_type: [J1/J1s]
      machine_tool_type: [FDM]
  - id: r-2
    title: NA Entry
    original_link: n/a
    author_name: Author B
    date_added: '2026-03-09'
    tags:
      machine_type: [SM_2.0]
      machine_tool_type: [LASER]
""",
        encoding="utf-8",
    )
    out = generate_readme.generate_readme(
        data_file=mini_repo / "data.yml", output_file=mini_repo / "README.out.md"
    )
    text = out.read_text(encoding="utf-8")
    assert "- [J1/J1s](#j1j1s)" in text
    assert "- [SM_2.0](#sm_20)" in text
    assert "#### [Scheme-less Entry](https://forum.snapmaker.com/t/123)" in text
    assert "#### NA Entry\n" in text
    assert "(n/a)" not in text


def test_generate_i18n_status_reports_missing_and_extra_keys(mini_repo: Path):
    (mini_repo / "locales" / "es.yml").write_text(
        'ui_title: "Awesome Snapmaker List"\nextra_unused_key: "foo"\n',
        encoding="utf-8",
    )
    out = generate_i18n_status.generate_i18n_status(
        locales_dir=mini_repo / "locales", output_file=mini_repo / "STATUS.md"
    )
    md = out.read_text(encoding="utf-8")
    assert "| `de` |" in md
    assert "| `es` |" in md
    assert "`extra_unused_key`" in md
    assert "`ui_subtitle`" in md


def test_build_site_is_deterministic_and_excludes_non_web_bloat(mini_repo: Path):
    dist = mini_repo / "dist"
    # Plant stale artifact to confirm build_site cleans dist first.
    dist.mkdir()
    (dist / "stale.html").write_text("old", encoding="utf-8")

    build_site.build_site(root=mini_repo, output_dir=dist)

    assert not (dist / "stale.html").exists()
    assert (dist / "index.html").is_file()
    assert (dist / "_headers").is_file()
    assert (dist / "data.yml").is_file()
    assert (dist / "locales" / "en.yml").is_file()
    assert (dist / "locales" / "de.yml").is_file()
    assert not (dist / "locales" / "screenshots").exists()
    assert (dist / "images" / "AwesomeList_TopImage.jpg").is_file()
    assert (dist / "images" / "Cropped_Lineup.jpg").is_file()
    assert (dist / "images" / "Cards_Files" / "demo-card-1" / "1.jpg").is_file()
    assert not (dist / "images" / "Snapmaker_Parts").exists()
    assert (dist / "de" / "index.html").is_file()
    assert (dist / "ar" / "index.html").is_file()
    assert (dist / "r" / "existing-mod-1" / "index.html").is_file()
