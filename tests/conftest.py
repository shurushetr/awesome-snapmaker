"""Shared pytest fixtures and path configuration for pipeline unit tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / ".github" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


@pytest.fixture()
def mini_repo(tmp_path: Path) -> Path:
    """Create a clean, minimal repository fixture inside `tmp_path`."""
    (tmp_path / "locales").mkdir()
    (tmp_path / "images" / "Cards_Files" / "demo-card-1").mkdir(parents=True)
    (tmp_path / "images" / "Snapmaker_Parts").mkdir(parents=True)

    (tmp_path / "data.yml").write_text(
        """project_info:
  title: Awesome Snapmaker List
  description: Curated Snapmaker resources.
  author_name: Maintainers
  author_link: https://github.com/shurushetr/awesome-snapmaker
  site_url: https://awesome-sm-list.xyz
  hero_image: /images/Cropped_Lineup.jpg
allowed_tags:
  machine_type:
    - SM_2.0
    - ARTISAN
    - U1
    - J1/J1s
    - RAY
    - UNIVERSAL
  machine_tool_type:
    - FDM
    - LASER
    - CNC
    - ROTARY
    - COMBINED
  record_type:
    - ARTICLE
    - FIRMWARE
    - MODS
    - VIDEO
  official_flag:
    - OFFICIAL
    - UNOFFICIAL
  difficulty:
    - BEGINNER
    - INTERMEDIATE
    - ADVANCED
  cost:
    - FREE
    - PAID
    - FREEMIUM
  language:
    - AR
    - DE
    - EN
    - ZH-CN
records:
  - id: existing-mod-1
    title: Existing Mod
    description: '<img src="/images/Cards_Files/demo-card-1/1.jpg" alt="Demo" class="float-right" /> Useful mod.'
    author_name: Maker One
    author_link: https://github.com/makerone
    original_link: https://github.com/makerone/existing-mod
    date_added: '2026-03-10'
    difficulty: BEGINNER
    cost: FREE
    language: EN
    tags:
      machine_type:
        - J1/J1s
      machine_tool_type:
        - FDM
      record_type:
        - MODS
      official_flag:
        - UNOFFICIAL
""",
        encoding="utf-8",
    )

    (tmp_path / "locales" / "en.yml").write_text(
        """ui_title: "Awesome Snapmaker List"
ui_subtitle: "Curated Snapmaker resources."
ui_filter_tips_label: "Filter Tips:"
ui_filter_tips: "Tap a tag once to include it, tap again to exclude it."
ui_search_placeholder: "Search resources..."
bot_duplicate: "Already exists:\\n\\n🔗 {link}"
bot_duplicate_issue: "Pending in {link}."
bot_rejected: "Executable links are not allowed."
bot_unique: "Thanks for submitting!"
bot_merged: "Merged into the directory!"
issue_description_label: "Resource Description"
issue_author_name_label: "Author Name"
issue_author_link_label: "Author Link"
issue_original_link_label: "Content Link (Original URL)"
issue_difficulty_label: "Difficulty Level"
issue_cost_label: "Cost"
issue_language_label: "Language"
issue_machine_type_label: "Machine Type(s)"
issue_machine_tool_type_label: "Machine Tool Type(s)"
issue_record_type_label: "Record Type(s)"
issue_official_label: "Official Snapmaker Resource?"
issue_official_no: "No"
issue_official_yes: "Yes"
issue_free_tags_label: "Free Tags"
issue_extra_btn1_label: "(Optional) Extra Button 1 - Label"
issue_extra_btn1_link: "(Optional) Extra Button 1 - Link"
tag_beginner: "BEGINNER"
tag_free: "FREE"
tag_en: "EN"
tag_de: "DE"
tag_fdm: "FDM"
tag_mods: "MODS"
""",
        encoding="utf-8",
    )

    (tmp_path / "locales" / "de.yml").write_text(
        """ui_title: "Awesome Snapmaker Liste"
ui_subtitle: "Kuratierte Snapmaker-Ressourcen."
ui_filter_tips_label: "Filter-Tipps:"
ui_filter_tips: "Einmal tippen zum Einschließen, erneut tippen zum Ausschließen."
ui_search_placeholder: "Ressourcen suchen..."
bot_duplicate: "Bereits vorhanden:\\n\\n🔗 {link}"
bot_duplicate_issue: "Ausstehend in {link}."
bot_rejected: "Ausführbare Links sind nicht erlaubt."
bot_unique: "Danke für deine Einreichung!"
bot_merged: "In das Verzeichnis aufgenommen!"
issue_description_label: "Ressourcenbeschreibung"
issue_author_name_label: "Autorenname"
issue_author_link_label: "Autorenlink"
issue_original_link_label: "Inhaltslink (Original-URL)"
issue_difficulty_label: "Schwierigkeitsgrad"
issue_cost_label: "Kosten"
issue_language_label: "Sprache"
issue_machine_type_label: "Maschinentyp(en)"
issue_machine_tool_type_label: "Werkzeugtyp(en)"
issue_record_type_label: "Ressourcentyp(en)"
issue_official_label: "Offizielle Snapmaker-Ressource?"
issue_official_no: "Nein"
issue_official_yes: "Ja"
issue_free_tags_label: "Freie Tags"
issue_extra_btn1_label: "(Optional) Zusätzlicher Button 1 - Beschriftung"
issue_extra_btn1_link: "(Optional) Zusätzlicher Button 1 - Link"
tag_beginner: "ANFÄNGER"
tag_free: "KOSTENLOS"
tag_en: "EN"
tag_de: "DE"
tag_fdm: "FDM"
tag_mods: "MODS"
""",
        encoding="utf-8",
    )

    (tmp_path / "locales" / "ar.yml").write_text(
        """ui_title: "قائمة سناب ميكر الرائعة"
ui_subtitle: "موارد سناب ميكر مختارة."
ui_filter_tips_label: "نصائح التصفية:"
ui_filter_tips: "اضغط مرة للتضمين ومرتين للاستبعاد."
ui_search_placeholder: "ابحث في الموارد..."
bot_duplicate: "موجود بالفعل:\\n\\n🔗 {link}"
bot_duplicate_issue: "قيد المراجعة في {link}."
bot_rejected: "الروابط التنفيذية غير مسموح بها."
bot_unique: "شكرا لمشاركتك!"
bot_merged: "تم الدمج بنجاح!"
issue_description_label: "وصف المورد"
issue_author_name_label: "اسم المؤلف"
issue_author_link_label: "رابط المؤلف"
issue_original_link_label: "رابط المحتوى (الرابط الأصلي)"
issue_difficulty_label: "مستوى الصعوبة"
issue_cost_label: "التكلفة"
issue_language_label: "اللغة"
issue_machine_type_label: "نوع الجهاز"
issue_machine_tool_type_label: "نوع الأداة"
issue_record_type_label: "نوع المورد"
issue_official_label: "مورد رسمي من سناب ميكر؟"
issue_official_no: "لا"
issue_official_yes: "نعم"
issue_free_tags_label: "وسوم حرة"
issue_extra_btn1_label: "(اختياري) زر إضافي 1 - التسمية"
issue_extra_btn1_link: "(اختياري) زر إضافي 1 - الرابط"
tag_beginner: "مبتدئ"
tag_free: "مجاني"
tag_en: "EN"
tag_de: "DE"
tag_fdm: "FDM"
tag_mods: "تعديلات"
""",
        encoding="utf-8",
    )

    (tmp_path / "index.html").write_text(
        """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Awesome Snapmaker List - 3D Printing, Laser, CNC</title>
    <meta name="description" content="Curated Snapmaker resources.">
    <link rel="icon" href="favicon.svg" type="image/svg+xml">
    <link rel="icon" href="favicon.ico" sizes="any">
    <link rel="stylesheet" href="styles.css">
    <meta property="og:title" content="Awesome Snapmaker List">
    <meta property="og:description" content="Curated Snapmaker resources.">
    <meta property="og:url" content="https://awesome-sm-list.xyz/">
    <meta name="twitter:title" content="Awesome Snapmaker List">
    <meta name="twitter:description" content="Curated Snapmaker resources.">
</head>
<body>
    <h1 data-i18n="ui_title">Awesome Snapmaker List</h1>
    <input type="search" placeholder="Search..." data-i18n-placeholder="ui_search_placeholder">
    <span data-i18n="ui_filter_tips"><strong>Filter Tips:</strong> Tap once to <span>Include</span> or <span>Exclude</span>.</span>
    <script type="module" src="js/main.js"></script>
</body>
</html>
""",
        encoding="utf-8",
    )
    (tmp_path / "404.html").write_text(
        '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><title>Not Found</title>'
        '<link rel="icon" href="/favicon.svg" type="image/svg+xml">'
        '<link rel="icon" href="/favicon.ico" sizes="any">'
        '<link rel="stylesheet" href="/styles.css"></head>'
        '<body><h1>Page not found</h1><a href="/">Back to Awesome Snapmaker List</a></body></html>\n',
        encoding="utf-8",
    )
    (tmp_path / "favicon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"></svg>\n',
        encoding="utf-8",
    )
    (tmp_path / "favicon.ico").write_bytes(b"\x00\x00\x01\x00")
    (tmp_path / "styles.css").write_text("body { margin: 0; }\n", encoding="utf-8")
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "main.js").write_text("console.log('ok');\n", encoding="utf-8")
    (tmp_path / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n\nSitemap: https://awesome-sm-list.xyz/sitemap.xml\n",
        encoding="utf-8",
    )
    (tmp_path / "_headers").write_text("/*\n  X-Content-Type-Options: nosniff\n", encoding="utf-8")
    (tmp_path / "images" / "AwesomeList_TopImage.jpg").write_bytes(b"img-top")
    (tmp_path / "images" / "Cropped_Lineup.jpg").write_bytes(b"img-hero")
    (tmp_path / "images" / "Cards_Files" / "demo-card-1" / "1.jpg").write_bytes(b"img-card")
    (tmp_path / "images" / "Snapmaker_Parts" / "unused_big.jpg").write_bytes(b"unused")
    (tmp_path / "locales" / "screenshots").mkdir()
    (tmp_path / "locales" / "screenshots" / "unused.png").write_bytes(b"unused-shot")

    return tmp_path
