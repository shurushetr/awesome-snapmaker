"""Unit and security tests for static generators and Cloudflare Workers Static Assets builder."""

from __future__ import annotations

import json
import re
import time
import tomllib
from html.parser import HTMLParser
from pathlib import Path
from xml.parsers import expat

import build_site
import generate_i18n_status
import generate_localized_pages
import generate_og_tags
import generate_readme
import generate_record_pages
import markdown_safe
import pytest
from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parent.parent


class _ScriptAndMetaInspector(HTMLParser):
    """Collect `<script>` tags (attrs + body) and `<meta>` refresh tags from HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.scripts: list[tuple[dict[str, str], str]] = []
        self.meta_refreshes: list[dict[str, str]] = []
        self.h1_count: int = 0
        self._in_script: bool = False
        self._cur_script_attrs: dict[str, str] = {}
        self._cur_script_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_lower == "script":
            self._in_script = True
            self._cur_script_attrs = attr_map
            self._cur_script_chunks = []
        elif tag_lower == "meta" and attr_map.get("http-equiv", "").lower() == "refresh":
            self.meta_refreshes.append(attr_map)
        elif tag_lower == "h1":
            self.h1_count += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_lower == "script":
            self.scripts.append((attr_map, ""))
        elif tag_lower == "meta" and attr_map.get("http-equiv", "").lower() == "refresh":
            self.meta_refreshes.append(attr_map)

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._cur_script_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_script:
            self.scripts.append((self._cur_script_attrs, "".join(self._cur_script_chunks)))
            self._in_script = False
            self._cur_script_attrs = {}
            self._cur_script_chunks = []


def _assert_zero_inline_executable_scripts(html_text: str, label: str) -> _ScriptAndMetaInspector:
    inspector = _ScriptAndMetaInspector()
    inspector.feed(html_text)
    inspector.close()

    for attrs, body in inspector.scripts:
        script_type = attrs.get("type", "").strip().lower()
        has_src = bool(attrs.get("src", "").strip())
        if script_type == "application/ld+json":
            assert not has_src, f"{label}: JSON-LD script must not carry src"
            assert "<" not in body, f"{label}: raw '<' found inside JSON-LD script"
            parsed = json.loads(body)
            assert isinstance(parsed, dict), f"{label}: JSON-LD must be a JSON object"
            continue
        assert has_src, f"{label}: forbidden inline executable <script> found"
        assert not body.strip(), f"{label}: external <script src=...> must not have inline body"

    return inspector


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
    assert 'href="../favicon.svg"' in de_html
    assert 'href="../favicon.ico"' in de_html
    assert 'src="../js/main.js"' in de_html
    # Nested <strong>/<span> inside original ui_filter_tips must be completely replaced!
    assert '<span data-i18n="ui_filter_tips">Nur Klartext-Tipps ohne kaputte Tags.</span>' in de_html
    assert "Include" not in de_html
    assert "</strong>" not in de_html

    ar_html = (dist / "ar" / "index.html").read_text(encoding="utf-8")
    assert '<html lang="ar" dir="rtl">' in ar_html
    assert 'content="https://awesome-sm-list.xyz/ar/"' in ar_html


def test_generate_record_pages_security_seo_and_static_landing(mini_repo: Path):
    rid, html_out = generate_record_pages.render_record_page(
        {
            "id": "safe-mod-42",
            "title": 'Mod "X" </script><script>alert(1)</script>',
            "description": (
                '<img src="images/Cards_Files/demo-card-1/1.jpg" alt="Mug" class="float-right" onerror="alert(1)" />\n'
                "Great **mod** with [safe link](https://forum.snapmaker.com/t/1) "
                "and [evil](javascript:alert(1)) and <svg onload=alert(1)>.\n\n"
                "| Pin | Signal |\n"
                "| --- | --- |\n"
                "| 1 | GND |\n\n"
                "# Heading inside description\n"
                "- Item one\n"
                "- Item two\n"
            ),
            "author_name": "Maker <script>x</script>",
            "author_link": "https://github.com/maker-x",
            "original_link": "https://www.github.com/maker-x/snapmaker-mod",
            "date_added": "2026-03-10",
            "difficulty": "INTERMEDIATE",
            "cost": "FREE",
            "language": "EN",
            "tags": {
                "machine_type": ["SM_2.0"],
                "machine_tool_type": ["ROTARY"],
                "record_type": ["CREATE"],
                "official_flag": ["UNOFFICIAL"],
                "free_tags": ["<b>custom</b>"],
            },
            "extra_buttons": [
                {"label": "Download STL", "link": "https://printables.com/model/42"},
                {"label": "Evil JS", "link": "javascript:alert(1)"},
            ],
        }
    )
    assert rid == "safe-mod-42"
    assert "<script>alert(1)</script>" not in html_out
    assert "onerror=" not in html_out
    assert "<svg onload" not in html_out
    assert "&lt;svg onload=alert(1)&gt;" in html_out
    assert "javascript:alert(1)" not in html_out
    assert "window.location.replace" not in html_out

    # Zero inline executable scripts, zero meta refresh, single H1.
    inspector = _assert_zero_inline_executable_scripts(html_out, "safe-mod-42")
    assert inspector.meta_refreshes == []
    assert inspector.h1_count == 1

    # SEO metadata, favicons, stylesheet, and absolute OG image.
    assert '<link rel="canonical" href="https://awesome-sm-list.xyz/r/safe-mod-42/">' in html_out
    assert '<meta name="description" content="' in html_out
    assert '<link rel="icon" href="/favicon.svg" type="image/svg+xml">' in html_out
    assert '<link rel="icon" href="/favicon.ico" sizes="any">' in html_out
    assert '<link rel="stylesheet" href="/styles.css">' in html_out
    assert (
        'content="https://awesome-sm-list.xyz/images/Cards_Files/demo-card-1/1.jpg"' in html_out
    )

    # Host preview CTA, extra button (safe only), back link, sanitized Markdown/table/tags.
    assert 'href="https://www.github.com/maker-x/snapmaker-mod"' in html_out
    assert "Open on <bdi>github.com</bdi>" in html_out
    assert "Download STL" in html_out
    assert "(<bdi>printables.com</bdi>)" in html_out
    assert "<bdi>Maker &lt;script&gt;x&lt;/script&gt;</bdi>" in html_out
    assert "Evil JS" not in html_out
    assert 'href="/#safe-mod-42"' in html_out
    assert "Back to Awesome Snapmaker List" in html_out
    assert 'class="float-right"' in html_out
    assert "<strong>mod</strong>" in html_out
    assert '<div class="table-scroll" tabindex="0" role="region"' in html_out
    assert "<h2>Heading inside description</h2>" in html_out
    assert "<ul><li>Item one</li><li>Item two</li></ul>" in html_out
    assert "ROTARY ATTACHMENT" in html_out
    assert "MAKE SOMETHING" in html_out
    assert "&lt;b&gt;custom&lt;/b&gt;" in html_out

    # JSON-LD payload validation.
    ld_scripts = [
        body for attrs, body in inspector.scripts if attrs.get("type") == "application/ld+json"
    ]
    assert len(ld_scripts) == 1
    ld_data = json.loads(ld_scripts[0])
    assert ld_data["@type"] == "WebPage"
    assert ld_data["url"] == "https://awesome-sm-list.xyz/r/safe-mod-42/"
    assert ld_data["mainEntity"]["@type"] == "CreativeWork"
    assert ld_data["mainEntity"]["url"] == "https://www.github.com/maker-x/snapmaker-mod"
    assert ld_data["mainEntity"]["datePublished"] == "2026-03-10"
    assert ld_data["mainEntity"]["author"]["name"] == "Maker <script>x</script>"

    # Dangerous javascript: image src must fall back to DEFAULT_IMAGE and drop inline <img>.
    assert (
        generate_record_pages.extract_image('<img src="javascript:alert(1)" />')
        == generate_record_pages.DEFAULT_IMAGE
    )
    assert generate_record_pages.render_markdown_safe('<img src="javascript:alert(1)" />') == ""

    # Unsafe original_link and author_link must not render hrefs.
    _, fallback_html = generate_record_pages.render_record_page(
        {
            "id": "unsafe-links-test",
            "title": "Fallback Test",
            "description": "#### Reference notes\n\nDetails here.",
            "original_link": "javascript:alert(1)",
            "author_name": "Anon",
            "author_link": "https://user:pass@example.com/profile",
        }
    )
    assert "javascript:alert(1)" not in fallback_html
    assert "user:pass@" not in fallback_html
    assert 'href="/#unsafe-links-test"' in fallback_html
    assert "<h2>Reference notes</h2>" in fallback_html

    # Path traversal and JS breakout IDs must be rejected.
    for bad_id in ("../../etc", 'foo");alert(1);//', "UpperCase-1", "bad_underscore", "", "a" * 129):
        with pytest.raises(ValueError, match="Invalid record id"):
            generate_record_pages.render_record_page({"id": bad_id, "title": "Evil"})


def test_generate_record_pages_hardening_against_redos_path_escapes_and_malformed_urls():
    """Regression suite for CWE-1333 ReDoS, CWE-22 image escapes, and A10 malformed URLs."""
    # 1. CWE-1333: Linear-time heading, table separator, and clean_description performance.
    t0 = time.monotonic()
    generate_record_pages.render_markdown_safe("# a" + (" " * 2500) + "!")
    generate_record_pages.render_markdown_safe((" " * 5000) + "!")
    generate_record_pages.clean_description(("\n" * 600) + "!")
    assert time.monotonic() - t0 < 0.25

    # 2. CWE-22 & control-char escapes on local image paths must fail closed.
    for bad_img in (
        "/images/%2e%2e/api/submit",
        "/images/.%2e/data.yml",
        "images/%2e%2e/data.yml",
        "/images/foo\\bar.jpg",
        "/images/foo?x=1",
        "/images/foo#frag",
        "/images/foo\nbar.jpg",
        "http://example.com/non-https.jpg",
        "https://127.0.0.1/internal.jpg",
        "http://169.254.169.254/latest/meta-data/",
    ):
        assert generate_record_pages.render_markdown_safe(f'<img src="{bad_img}" />') == ""
        assert (
            generate_record_pages.extract_image(f'<img src="{bad_img}" />')
            == generate_record_pages.DEFAULT_IMAGE
        )
    # HTML entity-encoded newline/tab in img src must not leak into og:image.
    assert (
        generate_record_pages.extract_image('<img src="/images/foo&#10;bar&#x09;baz">')
        == generate_record_pages.DEFAULT_IMAGE
    )

    # 3. A10: Malformed bracketed IPv6 URLs and BiDi overrides must fail closed without raising.
    for bad_url in (
        "https://[invalid",
        "https://foo]/bar",
        "https://example.com/\u202eevil",
    ):
        assert generate_record_pages.safe_external_url(bad_url) is None
        _, rendered = generate_record_pages.render_record_page(
            {
                "id": "malformed-url-safe",
                "title": "Malformed URL Test",
                "description": f'[link]({bad_url}) <img src="{bad_url}" width="١٢٣" />',
                "original_link": bad_url,
                "author_link": bad_url,
            }
        )
        assert bad_url not in rendered

    # 4. Non-ASCII digits in width/height must be rejected.
    img_rendered = generate_record_pages.render_markdown_safe(
        '<img src="/images/Cards_Files/a/1.jpg" width="١٢٣" height="400" alt="Pic" />'
    )
    assert 'width="' not in img_rendered
    assert 'height="400"' in img_rendered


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
    assert (dist / "404.html").is_file()
    assert (dist / "favicon.svg").is_file()
    assert (dist / "favicon.ico").is_file()
    assert (dist / "_headers").is_file()
    assert (dist / "robots.txt").is_file()
    assert (dist / "sitemap.xml").is_file()
    assert (dist / "js" / "main.js").is_file()
    assert (dist / "data.json").is_file()
    assert (dist / "data.yml").is_file()
    assert (dist / "locales" / "en.json").is_file()
    assert (dist / "locales" / "de.json").is_file()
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


def _parse_sitemap_xml(xml_text: str) -> list[dict[str, object]]:
    """Parse sitemap.xml using stdlib expat (strict XML 1.0, external entities disabled)."""
    urls: list[dict[str, object]] = []
    current_url: dict[str, object] | None = None
    current_tag: str | None = None
    text_chunks: list[str] = []

    def start_element(name: str, attrs: dict[str, str]) -> None:
        nonlocal current_url, current_tag, text_chunks
        if name == "url":
            current_url = {"loc": "", "lastmod": "", "links": []}
        elif current_url is not None and name in ("loc", "lastmod"):
            current_tag = name
            text_chunks = []
        elif current_url is not None and name.endswith(":link"):
            links = current_url["links"]
            assert isinstance(links, list)
            links.append(dict(attrs))

    def char_data(data: str) -> None:
        if current_tag is not None:
            text_chunks.append(data)

    def end_element(name: str) -> None:
        nonlocal current_url, current_tag, text_chunks
        if current_url is not None and name == current_tag:
            current_url[current_tag] = "".join(text_chunks).strip()
            current_tag = None
            text_chunks = []
        elif name == "url" and current_url is not None:
            urls.append(current_url)
            current_url = None

    parser = expat.ParserCreate()
    parser.StartElementHandler = start_element
    parser.CharacterDataHandler = char_data
    parser.EndElementHandler = end_element
    parser.Parse(xml_text.encode("utf-8"), True)
    return urls


def test_compile_data_json_xss_safety_and_locale_json_parity(mini_repo: Path):
    """Verify build_site compiles minified XSS-safe data.json and 100%-parity locales/*.json."""
    (mini_repo / "data.yml").write_text(
        """project_info:
  title: Awesome Snapmaker List
  description: Curated Snapmaker resources.
allowed_tags:
  machine_type: [U1]
  machine_tool_type: [FDM]
  record_type: [MODS]
  official_flag: [UNOFFICIAL]
  difficulty: [BEGINNER]
  cost: [FREE]
  language: [EN]
records:
  - id: xss-probe-1
    title: XSS Probe
    description: |
      # Inner Heading
      <script>pre()</script> Safe **bold** [link](https://example.com/guide) and [evil](javascript:alert(1)).
      <script>alert(1)</script><svg onload=alert(1)>
      <img src="/images/Cards_Files/demo-card-1/1.jpg" class="float-right evil" onerror="alert(1)" />
      <img src="/images/%2e%2e/data.yml" alt="traversal" />
    author_name: Tester
    original_link: https://example.com/xss-probe
    date_added: '2026-03-11'
    difficulty: BEGINNER
    cost: FREE
    language: EN
    tags:
      machine_type: [U1]
      machine_tool_type: [FDM]
      record_type: [MODS]
      official_flag: [UNOFFICIAL]
""",
        encoding="utf-8",
    )

    dist = mini_repo / "dist-p1"
    build_site.build_site(root=mini_repo, output_dir=dist)

    raw_json_text = (dist / "data.json").read_text(encoding="utf-8")
    assert "\n" not in raw_json_text, "data.json must be minified"
    compiled = json.loads(raw_json_text)
    assert len(compiled["records"]) == 1
    rec = compiled["records"][0]
    desc_html = rec["description_html"]
    assert "<h4>Inner Heading</h4>" in desc_html
    assert "<strong>bold</strong>" in desc_html
    assert 'href="https://example.com/guide"' in desc_html
    assert 'class="float-right"' in desc_html
    assert "float-right evil" not in desc_html
    assert "<script>" not in desc_html
    assert "<svg" not in desc_html
    assert "onerror=" not in desc_html
    assert "javascript:alert" not in desc_html
    assert "%2e%2e" not in desc_html
    # Raw description preserved for Fuse.js search & fallback.
    assert "Inner Heading" in rec["description"]
    # Backwards-compatible YAML preserved.
    assert (dist / "data.yml").is_file()

    # Locales JSON parity against source YAML.
    yaml = YAML(typ="safe")
    for yml_path in sorted((mini_repo / "locales").glob("*.yml")):
        json_path = dist / "locales" / f"{yml_path.stem}.json"
        assert json_path.is_file()
        assert json.loads(json_path.read_text(encoding="utf-8")) == yaml.load(
            yml_path.read_text(encoding="utf-8")
        )


def test_localized_ssr_translates_title_aria_canonical_jsonld_and_record_count():
    """Verify localized HTML rewriting translates title/aria-label, canonical, JSON-LD, and counts."""
    template = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Awesome Snapmaker List</title>
    <meta name="description" content="Base EN description.">
    <link rel="canonical" href="https://awesome-sm-list.xyz/">
    <script type="application/ld+json">{"@context":"https://schema.org","@type":"WebSite","name":"Awesome Snapmaker List","url":"https://awesome-sm-list.xyz/","description":"Base","inLanguage":"en","potentialAction":{"@type":"SearchAction","target":{"@type":"EntryPoint","urlTemplate":"https://awesome-sm-list.xyz/?q={search_term_string}"},"query-input":"required name=search_term_string"}}</script>
    <meta property="og:description" content="Base. Currently tracking 227 awesome mods, tools, and guides.">
    <meta name="twitter:description" content="Base. Currently tracking 227 awesome mods, tools, and guides.">
</head>
<body>
    <button id="tour-btn" title="Open quick guide" aria-label="Open quick guide" data-i18n-title="ui_aria_help" data-i18n-aria-label="ui_aria_help">?</button>
    <script type="module" src="js/main.js"></script>
</body>
</html>"""

    out = generate_localized_pages.rewrite_localized_html(
        template,
        "de",
        {
            "ui_title": 'Liste "DE" </script><script>x</script>',
            "ui_subtitle": "Kuratierte Snapmaker-Ressourcen.",
            "ui_meta_count": "{count} kuratierte Ressourcen",
            "ui_aria_help": 'Kurzanleitung "öffnen"',
        },
        record_count=227,
    )
    assert '<link rel="canonical" href="https://awesome-sm-list.xyz/de/">' in out
    assert 'content="Kuratierte Snapmaker-Ressourcen. (227 kuratierte Ressourcen)"' in out
    assert 'title="Kurzanleitung &quot;öffnen&quot;"' in out
    assert 'aria-label="Kurzanleitung &quot;öffnen&quot;"' in out
    assert 'src="../js/main.js"' in out
    assert "</script><script>x</script>" not in out

    inspector = _assert_zero_inline_executable_scripts(out, "de-ssr-test")
    ld_bodies = [b for attrs, b in inspector.scripts if attrs.get("type") == "application/ld+json"]
    assert len(ld_bodies) == 1
    ld = json.loads(ld_bodies[0])
    assert ld["url"] == "https://awesome-sm-list.xyz/de/"
    assert ld["inLanguage"] == "de"
    assert "(227 kuratierte Ressourcen)" in ld["description"]
    assert ld["potentialAction"]["target"]["urlTemplate"] == "https://awesome-sm-list.xyz/de/?q={search_term_string}"

    # Shared module exports remain intact.
    assert markdown_safe.render_markdown_safe("# T", base_heading_level=4) == "<h4>T</h4>"


def test_real_dist_build_has_zero_inline_scripts_and_complete_static_contracts(tmp_path: Path):
    """Build the real repository into tmp_path and enforce Phase 0 + Phase 1 dist contracts."""
    dist = tmp_path / "dist"
    build_site.build_site(root=REPO_ROOT, output_dir=dist)

    # Core required static files enter dist/.
    for rel in (
        "index.html",
        "404.html",
        "favicon.svg",
        "favicon.ico",
        "_headers",
        "styles.css",
        "robots.txt",
        "sitemap.xml",
        "data.json",
        "data.yml",
        "js/main.js",
        "locales/en.json",
    ):
        assert (dist / rel).is_file(), f"Missing built asset: {rel}"

    # Verify robots.txt references canonical sitemap.
    robots_txt = (dist / "robots.txt").read_text(encoding="utf-8")
    assert "Sitemap: https://awesome-sm-list.xyz/sitemap.xml" in robots_txt

    # Verify compiled data.json & locales/*.json parity on real repo.
    compiled_data = json.loads((dist / "data.json").read_text(encoding="utf-8"))
    record_count = len(compiled_data["records"])
    assert record_count == 227
    for rec in compiled_data["records"]:
        assert isinstance(rec.get("description_html"), str)
        assert "<script" not in rec["description_html"].lower()

    yaml = YAML(typ="safe")
    locale_files = sorted((REPO_ROOT / "locales").glob("*.yml"))
    assert len(locale_files) == 13
    for loc_yml in locale_files:
        loc_json_path = dist / "locales" / f"{loc_yml.stem}.json"
        assert loc_json_path.is_file()
        assert json.loads(loc_json_path.read_text(encoding="utf-8")) == yaml.load(
            loc_yml.read_text(encoding="utf-8")
        )

    # Verify sitemap.xml has 240 valid canonical URLs (1 root + 12 locales + 227 records).
    sitemap_urls = _parse_sitemap_xml((dist / "sitemap.xml").read_text(encoding="utf-8"))
    locs = [str(u["loc"]) for u in sitemap_urls]
    assert len(locs) == 1 + (len(locale_files) - 1) + record_count == 240
    assert len(set(locs)) == 240
    assert locs[0] == "https://awesome-sm-list.xyz/"
    for entry in sitemap_urls[: len(locale_files)]:
        links = entry["links"]
        assert isinstance(links, list)
        hreflangs = [lnk["hreflang"] for lnk in links]
        assert len(hreflangs) == 14
        assert "x-default" in hreflangs
        assert "en" in hreflangs

    # Verify zero removed CDN references and zero inline executable scripts across ALL HTML files.
    banned_cdn_tokens = ("js-yaml", "marked.umd", "dompurify", "driver.js", "driver.css")
    html_files = sorted(dist.rglob("*.html"))
    assert len(html_files) == 241  # index + 404 + 12 localized + 227 records

    record_pages_checked = 0
    localized_pages_checked = 0
    for html_file in html_files:
        rel = html_file.relative_to(dist).as_posix()
        content = html_file.read_text(encoding="utf-8")
        inspector = _assert_zero_inline_executable_scripts(content, rel)
        assert inspector.meta_refreshes == [], f"{rel}: unexpected meta refresh redirect"
        lower_content = content.lower()
        for token in banned_cdn_tokens:
            assert token not in lower_content, f"{rel}: banned CDN reference {token!r} still present"

        if rel == "index.html":
            assert '<link rel="canonical" href="https://awesome-sm-list.xyz/">' in content
            assert content.count('rel="alternate" hreflang="') == 14
            assert 'rel="preload" as="image" href="/images/Cropped_Lineup.jpg" fetchpriority="high"' in content
            assert '<script defer src="https://cdn.jsdelivr.net/npm/fuse.js@7.2.0/dist/fuse.min.js"' in content
            assert '<script type="module" src="js/main.js"></script>' in content
            assert 'id="help-modal"' in content
            assert 'id="tour-prompt-overlay"' not in content
        elif rel == "404.html":
            assert '<link rel="stylesheet" href="/styles.css">' in content
            assert '<link rel="icon" href="/favicon.svg"' in content
            assert '<link rel="icon" href="/favicon.ico"' in content
            assert 'href="/"' in content
            assert inspector.h1_count == 1
        elif rel.startswith("r/") and rel.endswith("/index.html"):
            record_pages_checked += 1
            assert '<link rel="canonical" href="https://awesome-sm-list.xyz/' in content
            assert '<meta name="description" content="' in content
            assert '<link rel="stylesheet" href="/styles.css">' in content
            assert '<link rel="icon" href="/favicon.svg"' in content
            assert '<link rel="icon" href="/favicon.ico"' in content
            assert "Back to Awesome Snapmaker List" in content
            assert inspector.h1_count == 1
        elif rel.endswith("/index.html"):
            localized_pages_checked += 1
            lang_slug = rel.split("/", 1)[0]
            assert f'<link rel="canonical" href="https://awesome-sm-list.xyz/{lang_slug}/">' in content
            assert content.count('rel="alternate" hreflang="') == 14
            assert f"({record_count}" in content or f"{record_count} " in content
            assert '<script type="module" src="../js/main.js"></script>' in content
            assert 'id="help-modal"' in content

    assert localized_pages_checked == 12
    assert record_pages_checked == 227


def test_frontend_esm_has_zero_raw_html_sinks_and_workflows_are_deduplicated():
    """Verify js/*.js has zero innerHTML sinks and deploy-pages.yml is workflow_dispatch-only."""
    js_files = sorted((REPO_ROOT / "js").glob("*.js"))
    assert len(js_files) >= 6
    forbidden_sink_re = re.compile(
        r"\.(?:innerHTML|outerHTML|insertAdjacentHTML)\b|\bdocument\.write\b|\beval\s*\("
    )
    for js_file in js_files:
        text = js_file.read_text(encoding="utf-8")
        assert not forbidden_sink_re.search(text), f"Forbidden DOM/eval sink found in {js_file.name}"

    deploy_wf = YAML(typ="safe").load(
        (REPO_ROOT / ".github" / "workflows" / "deploy-pages.yml").read_text(encoding="utf-8")
    )
    triggers = deploy_wf.get("on") or deploy_wf.get(True)
    assert isinstance(triggers, dict)
    assert "workflow_dispatch" in triggers
    assert "push" not in triggers


def test_wrangler_headers_and_spdx_license_contracts():
    """Verify wrangler.toml 404-page routing, CSP analytics allow-list, and CC0-1.0 LICENSE."""
    wrangler_cfg = tomllib.loads((REPO_ROOT / "wrangler.toml").read_text(encoding="utf-8"))
    assets = wrangler_cfg.get("assets")
    assert isinstance(assets, dict)
    assert assets.get("directory") == "./dist"
    assert assets.get("not_found_handling") == "404-page"
    assert "/api" in (assets.get("run_worker_first") or [])
    assert "/api/*" in (assets.get("run_worker_first") or [])

    headers_text = (REPO_ROOT / "_headers").read_text(encoding="utf-8")
    csp_lines = [
        line.split(":", 1)[1].strip()
        for line in headers_text.splitlines()
        if line.strip().lower().startswith("content-security-policy:")
    ]
    assert len(csp_lines) == 1
    directives: dict[str, list[str]] = {}
    for directive in csp_lines[0].split(";"):
        parts = directive.strip().split()
        if parts:
            directives[parts[0].lower()] = parts[1:]

    script_src = directives.get("script-src", [])
    style_src = directives.get("style-src", [])
    connect_src = directives.get("connect-src", [])
    assert "https://static.cloudflareinsights.com" in script_src
    assert "'unsafe-inline'" not in script_src
    assert "https://cdn.jsdelivr.net" not in style_src
    assert "https://cloudflareinsights.com" in connect_src
    assert "/data.json\n  Cache-Control: public, max-age=300, stale-while-revalidate=3600" in headers_text

    license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith("Creative Commons Legal Code\n\nCC0 1.0 Universal\n")
    assert "[![" not in license_text
