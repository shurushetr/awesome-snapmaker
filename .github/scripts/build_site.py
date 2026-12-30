"""Deterministic Cloudflare Workers Static Assets site builder (`./dist/`).

Copies core web assets (`index.html`, `404.html`, `styles.css`, `robots.txt`,
`favicon.svg`, `favicon.ico`, optional `_headers`, native ESM `js/*.js`,
backwards-compatible `data.yml` & `locales/*.yml`, and strictly the
web-rendered subset of `images/`), compiles minified `dist/data.json` (with
build-time sanitized `description_html` per record) and `dist/locales/*.json`,
and generates localized pages, `/r/<id>/` static landing pages, and
`dist/sitemap.xml`.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

from generate_localized_pages import generate_pages
from generate_record_pages import generate_record_pages
from issue_parser import default_base_dir, is_valid_lang
from markdown_safe import DATE_RE, RECORD_ID_RE, SITE_ORIGIN, render_markdown_safe
from ruamel.yaml import YAML

REQUIRED_ROOT_FILES: tuple[str, ...] = (
    "index.html",
    "404.html",
    "styles.css",
    "data.yml",
    "robots.txt",
    "favicon.svg",
    "favicon.ico",
)
OPTIONAL_ROOT_FILES: tuple[str, ...] = (
    "_headers",
    "favicon.png",
)
WEB_IMAGE_FILES: tuple[str, ...] = ("AwesomeList_TopImage.jpg", "Cropped_Lineup.jpg")
WEB_IMAGE_DIRS: tuple[str, ...] = ("Cards_Files",)


def _xml_escape(value: str) -> str:
    """Escape XML special characters deterministically for sitemap output."""
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _load_yaml_mapping(filepath: Path) -> dict[str, Any]:
    with open(filepath, encoding="utf-8") as fh:
        loaded = YAML(typ="safe").load(fh)
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise TypeError(f"Expected YAML mapping in {filepath}")
    return loaded


def compile_data_json(data_yml_path: Path, output_json_path: Path) -> dict[str, Any]:
    """Compile `data.yml` into minified `data.json` with sanitized `description_html`.

    Preserves the raw `description` field for client-side Fuse.js search and
    fail-closed plain-text fallback while pre-rendering `description_html` using
    the shared linear-time XSS-safe Markdown sanitizer (`base_heading_level=4`
    so card inner headings stay below `<h3 class="card-title">`).
    """
    raw_data = _load_yaml_mapping(data_yml_path)
    compiled: dict[str, Any] = dict(raw_data)

    raw_records = raw_data.get("records")
    compiled_records: list[dict[str, Any]] = []
    if isinstance(raw_records, list):
        for rec in raw_records:
            if not isinstance(rec, dict):
                continue
            item = dict(rec)
            item["description_html"] = render_markdown_safe(
                str(rec.get("description") or ""),
                base_heading_level=4,
            )
            compiled_records.append(item)
    compiled["records"] = compiled_records

    output_json_path.write_text(
        json.dumps(compiled, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return compiled


def compile_locales_json(src_locales: Path, dst_locales: Path) -> list[str]:
    """Copy `locales/*.yml` and compile minified `locales/*.json`, returning sorted locale codes."""
    dst_locales.mkdir(parents=True, exist_ok=True)
    locale_codes: list[str] = []

    for yml_file in sorted(src_locales.glob("*.yml")):
        lang_code = yml_file.stem.lower()
        if not is_valid_lang(lang_code):
            raise ValueError(f"Invalid locale filename: {yml_file.name}")

        # Keep `.yml` for backwards compatibility while serving minified `.json` to the web app.
        shutil.copy2(yml_file, dst_locales / yml_file.name)
        locale_dict = _load_yaml_mapping(yml_file)
        json_path = dst_locales / f"{lang_code}.json"
        json_path.write_text(
            json.dumps(locale_dict, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        locale_codes.append(lang_code)

    return locale_codes


def generate_sitemap(
    records: list[dict[str, Any]],
    locale_codes: list[str],
    output_file: Path,
    *,
    site_origin: str = SITE_ORIGIN,
) -> Path:
    """Generate `sitemap.xml` covering `/`, all `/<lang>/`, and all `/r/<id>/` canonical URLs."""
    origin = site_origin.rstrip("/")
    normalized_locales: list[str] = []
    for code in sorted(set(c.strip().lower() for c in locale_codes)):
        if not is_valid_lang(code):
            raise ValueError(f"Invalid locale code for sitemap: {code!r}")
        normalized_locales.append(code)

    # Order `en` first, followed by sorted non-English locales, for deterministic xhtml:link blocks.
    ordered_hreflangs: list[tuple[str, str]] = []
    if "en" in normalized_locales:
        ordered_hreflangs.append(("en", f"{origin}/"))
    for code in normalized_locales:
        if code != "en":
            ordered_hreflangs.append((code, f"{origin}/{code}/"))
    ordered_hreflangs.append(("x-default", f"{origin}/"))

    valid_dates = [
        str(rec.get("date_added") or "").strip()
        for rec in records
        if isinstance(rec, dict) and DATE_RE.fullmatch(str(rec.get("date_added") or "").strip())
    ]
    latest_date = max(valid_dates) if valid_dates else ""

    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:xhtml="http://www.w3.org/1999/xhtml">',
    ]

    # Root `/` and all localized `/<lang>/` shells with full reciprocal hreflang alternates.
    shell_urls: list[str] = [f"{origin}/"] + [
        f"{origin}/{code}/" for code in normalized_locales if code != "en"
    ]
    for loc_url in shell_urls:
        lines.append("  <url>")
        lines.append(f"    <loc>{_xml_escape(loc_url)}</loc>")
        if latest_date:
            lines.append(f"    <lastmod>{_xml_escape(latest_date)}</lastmod>")
        for hreflang, alt_href in ordered_hreflangs:
            lines.append(
                f'    <xhtml:link rel="alternate" hreflang="{_xml_escape(hreflang)}" '
                f'href="{_xml_escape(alt_href)}" />'
            )
        lines.append("  </url>")

    # All canonical `/r/<id>/` resource detail pages.
    seen_ids: set[str] = set()
    for rec in records:
        if not isinstance(rec, dict):
            continue
        rid = str(rec.get("id") or "")
        if not RECORD_ID_RE.fullmatch(rid):
            raise ValueError(f"Invalid record id {rid!r} for sitemap")
        if rid in seen_ids:
            continue
        seen_ids.add(rid)

        rec_url = f"{origin}/r/{rid}/"
        rec_date = str(rec.get("date_added") or "").strip()
        lines.append("  <url>")
        lines.append(f"    <loc>{_xml_escape(rec_url)}</loc>")
        if DATE_RE.fullmatch(rec_date):
            lines.append(f"    <lastmod>{_xml_escape(rec_date)}</lastmod>")
        lines.append("  </url>")

    lines.append("</urlset>")
    output_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_file


def build_site(
    root: str | Path | None = None,
    output_dir: str | Path | None = None,
) -> Path:
    """Build the complete static site deterministically into `output_dir` (default `./dist`)."""
    repo_root = Path(root).resolve() if root else default_base_dir()
    dist_dir = Path(output_dir).resolve() if output_dir else (repo_root / "dist").resolve()

    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)

    for fname in REQUIRED_ROOT_FILES:
        src = repo_root / fname
        if not src.is_file():
            raise FileNotFoundError(f"Required web asset missing: {src}")
        shutil.copy2(src, dist_dir / fname)

    for fname in OPTIONAL_ROOT_FILES:
        src = repo_root / fname
        if src.is_file():
            shutil.copy2(src, dist_dir / fname)

    # Copy native ESM modules (`js/*.js`); `js/main.js` is required.
    src_js = repo_root / "js"
    if not src_js.is_dir() or not (src_js / "main.js").is_file():
        raise FileNotFoundError(f"Required native ESM entry missing: {src_js / 'main.js'}")
    dst_js = dist_dir / "js"
    dst_js.mkdir(parents=True, exist_ok=True)
    for js_file in sorted(src_js.glob("*.js")):
        shutil.copy2(js_file, dst_js / js_file.name)

    # Compile `data.yml` -> minified `dist/data.json` (with pre-compiled sanitized `description_html`).
    compiled_data = compile_data_json(repo_root / "data.yml", dist_dir / "data.json")
    records = compiled_data.get("records") or []

    # Copy ONLY locales/*.yml and compile minified locales/*.json (excluding screenshots/reports).
    src_locales = repo_root / "locales"
    if not src_locales.is_dir():
        raise FileNotFoundError(f"Locales directory missing: {src_locales}")
    locale_codes = compile_locales_json(src_locales, dist_dir / "locales")

    # Copy ONLY web-needed images (skips multi-MB GitHub-linked archives).
    src_images = repo_root / "images"
    dst_images = dist_dir / "images"
    dst_images.mkdir(parents=True, exist_ok=True)
    for img_name in WEB_IMAGE_FILES:
        img_src = src_images / img_name
        if img_src.is_file():
            shutil.copy2(img_src, dst_images / img_name)
    for dir_name in WEB_IMAGE_DIRS:
        dir_src = src_images / dir_name
        if dir_src.is_dir():
            shutil.copytree(dir_src, dst_images / dir_name)

    generate_pages(
        locales_dir=src_locales,
        index_file=repo_root / "index.html",
        dist_dir=dist_dir,
        record_count=len(records),
    )
    generate_record_pages(
        data_file=repo_root / "data.yml",
        dist_dir=dist_dir,
    )
    generate_sitemap(
        records=records,
        locale_codes=locale_codes,
        output_file=dist_dir / "sitemap.xml",
    )

    print(f"Built static site deterministically into {dist_dir}")
    return dist_dir


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build Cloudflare Pages site into ./dist.")
    parser.add_argument("--root", help="Repository root directory")
    parser.add_argument("--output", help="Output dist directory (default: <root>/dist)")
    args = parser.parse_args(argv)
    build_site(root=args.root, output_dir=args.output)


if __name__ == "__main__":
    main()
