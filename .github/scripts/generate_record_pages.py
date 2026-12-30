"""Generate CSP-clean static resource landing pages under `dist/r/<id>/index.html`.

Produces styled, indexable Light+Dark static HTML pages reusing `/styles.css`
with zero inline executable `<script>` tags, full `<meta name="description">`,
`<link rel="canonical">`, Open Graph / Twitter metadata, Schema.org JSON-LD,
sanitized Markdown/HTML descriptions, destination host previews, and a direct
return link to `/#<id>`.

Delegates hardened linear-time Markdown/HTML sanitization, URL validation,
and JSON-LD escaping to `.github/scripts/markdown_safe.py`.
"""

from __future__ import annotations

import argparse
import html
from datetime import date
from pathlib import Path
from typing import Any

from issue_parser import default_base_dir
from markdown_safe import (
    ALLOWED_IMG_CLASSES,
    BIDI_CONTROL_RE,
    CONTROL_OR_WS_RE,
    DATE_RE,
    DEFAULT_IMAGE,
    DIM_RE,
    MAX_URL_LENGTH,
    RECORD_ID_RE,
    SITE_NAME,
    SITE_ORIGIN,
    clean_description,
    extract_display_host,
    extract_image,
    render_markdown_safe,
    safe_external_url,
    safe_json_ld,
)
from ruamel.yaml import YAML

REPO_URL = "https://github.com/shurushetr/awesome-snapmaker"

TAG_DISPLAY_LABELS: dict[str, str] = {
    "ROTARY": "ROTARY ATTACHMENT",
    "CREATE": "MAKE SOMETHING",
}

_EXTERNAL_ICON_SVG = (
    '<svg class="btn-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
    'aria-hidden="true">'
    '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
    '<polyline points="15 3 21 3 21 9"/>'
    '<line x1="10" y1="14" x2="21" y2="3"/>'
    "</svg>"
)

__all__ = [
    "ALLOWED_IMG_CLASSES",
    "BIDI_CONTROL_RE",
    "CONTROL_OR_WS_RE",
    "DATE_RE",
    "DEFAULT_IMAGE",
    "DIM_RE",
    "MAX_URL_LENGTH",
    "RECORD_ID_RE",
    "REPO_URL",
    "SITE_NAME",
    "SITE_ORIGIN",
    "TAG_DISPLAY_LABELS",
    "clean_description",
    "extract_display_host",
    "extract_image",
    "generate_record_pages",
    "load_yaml",
    "render_markdown_safe",
    "render_record_page",
    "safe_external_url",
]


def load_yaml(filepath: Path) -> dict[str, Any]:
    with open(filepath, encoding="utf-8") as f:
        data = YAML(typ="safe").load(f)
    if not isinstance(data, dict):
        raise TypeError(f"Expected YAML mapping in {filepath}")
    return data


def _format_human_date(raw_date: str) -> str:
    """Format `YYYY-MM-DD` into concise human-readable English (e.g. `Mar 9, 2026`)."""
    try:
        parsed = date.fromisoformat(raw_date)
    except ValueError:
        return raw_date
    return f"{parsed.strftime('%b')} {parsed.day}, {parsed.year}"


def _display_tag(raw_tag: str) -> str:
    return TAG_DISPLAY_LABELS.get(raw_tag, raw_tag)


def _collect_tags(record: dict[str, Any]) -> tuple[list[tuple[str, str]], list[str]]:
    """Collect `(label, css_class)` badge tuples and plain keyword strings."""
    badges: list[tuple[str, str]] = []
    keywords: list[str] = []
    rec_tags = record.get("tags") if isinstance(record.get("tags"), dict) else {}

    def _add_list(field: str, css_class: str) -> None:
        vals = rec_tags.get(field)
        if not isinstance(vals, list):
            return
        for raw in vals:
            text = str(raw or "").strip()
            if not text:
                continue
            label = _display_tag(text)
            cls = css_class
            if field == "official_flag":
                cls = "unofficial" if text.upper() == "UNOFFICIAL" else "official"
            badges.append((label, cls))
            keywords.append(label)

    _add_list("machine_type", "machine")
    _add_list("machine_tool_type", "tool")
    _add_list("record_type", "type")
    _add_list("official_flag", "official")

    for scalar_field, css_class in (
        ("difficulty", "difficulty"),
        ("cost", "cost"),
        ("language", "language"),
    ):
        val = str(record.get(scalar_field) or "").strip()
        if val and val.upper() != "N/A":
            badges.append((val, css_class))
            keywords.append(val)

    free_tags = rec_tags.get("free_tags")
    if isinstance(free_tags, list):
        for raw in free_tags:
            text = str(raw or "").strip()
            if text:
                badges.append((text, ""))
                keywords.append(text)

    return badges, keywords


def render_record_page(record: dict[str, Any]) -> tuple[str, str]:
    """Validate `record['id']` and render its CSP-clean static HTML landing page."""
    rid = str(record.get("id") or "")
    if not RECORD_ID_RE.fullmatch(rid):
        raise ValueError(f"Invalid record id {rid!r}; must match ^[a-z0-9-]{{1,128}}$")

    title = str(record.get("title") or "Unknown Resource").strip() or "Unknown Resource"
    raw_desc = str(record.get("description") or "")
    clean_desc = clean_description(raw_desc)
    img_url = extract_image(raw_desc)
    canonical_url = f"{SITE_ORIGIN}/r/{rid}/"

    orig_url = safe_external_url(record.get("original_link"))
    author_name = str(record.get("author_name") or "").strip()
    author_url = safe_external_url(record.get("author_link"))
    date_added = str(record.get("date_added") or "").strip()
    language = str(record.get("language") or "").strip()

    safe_title = html.escape(title, quote=True)
    safe_desc = html.escape(clean_desc, quote=True)
    safe_img = html.escape(img_url, quote=True)
    safe_rid = html.escape(rid, quote=True)
    safe_canonical = html.escape(canonical_url, quote=True)

    # Metadata line (Author + Date added).
    meta_parts: list[str] = []
    if author_name:
        safe_author = html.escape(author_name, quote=True)
        if author_url:
            meta_parts.append(
                f'<span>By <a href="{html.escape(author_url, quote=True)}" '
                f'target="_blank" rel="noopener noreferrer"><bdi>{safe_author}</bdi></a></span>'
            )
        else:
            meta_parts.append(f"<span>By <bdi>{safe_author}</bdi></span>")
    if date_added:
        safe_date = html.escape(date_added, quote=True)
        if DATE_RE.fullmatch(date_added):
            human_date = html.escape(_format_human_date(date_added), quote=True)
            meta_parts.append(
                f'<span>Added <time datetime="{safe_date}">{human_date}</time></span>'
            )
        else:
            meta_parts.append(f"<span>Added {safe_date}</span>")

    meta_html = (
        '<p class="record-detail-meta">'
        + '<span class="record-meta-sep" aria-hidden="true">&middot;</span>'.join(meta_parts)
        + "</p>"
        if meta_parts
        else ""
    )

    # Primary external CTA with host preview + optional extra buttons.
    action_buttons: list[str] = []
    if orig_url:
        host_preview = html.escape(extract_display_host(orig_url), quote=True)
        safe_orig = html.escape(orig_url, quote=True)
        action_buttons.append(
            f'<a href="{safe_orig}" class="btn primary-btn record-primary-cta" '
            f'target="_blank" rel="noopener noreferrer">'
            f"<span>Open on <bdi>{host_preview}</bdi></span>"
            f"{_EXTERNAL_ICON_SVG}</a>"
        )
    else:
        action_buttons.append(
            f'<a href="/#{safe_rid}" class="btn primary-btn record-primary-cta">'
            f"Back to {SITE_NAME}</a>"
        )

    raw_extra = record.get("extra_buttons")
    if isinstance(raw_extra, list):
        for btn in raw_extra:
            if not isinstance(btn, dict):
                continue
            extra_url = safe_external_url(btn.get("link"))
            extra_label = str(btn.get("label") or "").strip()
            if not extra_url or not extra_label:
                continue
            safe_extra_url = html.escape(extra_url, quote=True)
            safe_extra_label = html.escape(extra_label, quote=True)
            extra_host = html.escape(extract_display_host(extra_url), quote=True)
            action_buttons.append(
                f'<a href="{safe_extra_url}" class="btn secondary-btn record-extra-cta" '
                f'target="_blank" rel="noopener noreferrer">'
                f'<span>{safe_extra_label} <span class="cta-host-muted">(<bdi>{extra_host}</bdi>)</span></span>'
                f"{_EXTERNAL_ICON_SVG}</a>"
            )

    actions_html = (
        '<div class="record-detail-actions">\n'
        + "\n".join(f"                {b}" for b in action_buttons)
        + "\n            </div>"
    )

    # Sanitized rich description HTML (`base_heading_level=2` under page `<h1>`).
    desc_html_inner = render_markdown_safe(raw_desc, base_heading_level=2)
    desc_section_html = (
        f'<div class="card-description record-detail-description">\n{desc_html_inner}\n</div>'
        if desc_html_inner
        else ""
    )

    # Categorized tags + explicit return link at bottom of card.
    badges, keywords = _collect_tags(record)
    footer_inner_parts: list[str] = []
    if badges:
        spans = [
            f'<span class="tag{" " + cls if cls else ""}">{html.escape(label, quote=True)}</span>'
            for label, cls in badges
        ]
        footer_inner_parts.append(
            '                <div class="card-tags" aria-label="Resource tags">\n'
            + "\n".join(f"                    {s}" for s in spans)
            + "\n                </div>"
        )
    footer_inner_parts.append(
        f'                <a class="record-footer-back" href="/#{safe_rid}">'
        f'<span aria-hidden="true">&larr;</span><span>Back to {SITE_NAME}</span></a>'
    )
    tags_html = (
        '<footer class="record-detail-footer">\n'
        + "\n".join(footer_inner_parts)
        + "\n            </footer>"
    )

    # Structured Schema.org JSON-LD.
    main_entity: dict[str, Any] = {
        "@type": "CreativeWork",
        "name": title,
        "description": clean_desc,
        "image": img_url,
    }
    if orig_url:
        main_entity["url"] = orig_url
    if DATE_RE.fullmatch(date_added):
        main_entity["datePublished"] = date_added
    if language and language.upper() != "N/A":
        main_entity["inLanguage"] = language
    if author_name:
        author_obj: dict[str, Any] = {"@type": "Person", "name": author_name}
        if author_url:
            author_obj["url"] = author_url
        main_entity["author"] = author_obj
    if keywords:
        main_entity["keywords"] = keywords

    json_ld_payload: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": title,
        "description": clean_desc,
        "url": canonical_url,
        "isPartOf": {
            "@type": "WebSite",
            "name": SITE_NAME,
            "url": f"{SITE_ORIGIN}/",
        },
        "mainEntity": main_entity,
    }
    serialized_json_ld = safe_json_ld(json_ld_payload)

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
    <meta name="theme-color" media="(prefers-color-scheme: light)" content="#f8f9fa">
    <meta name="theme-color" media="(prefers-color-scheme: dark)" content="#121212">
    <title>{safe_title} - {SITE_NAME}</title>
    <meta name="description" content="{safe_desc}">
    <link rel="canonical" href="{safe_canonical}">
    <link rel="icon" href="/favicon.svg" type="image/svg+xml">
    <link rel="icon" href="/favicon.ico" sizes="any">
    <link rel="stylesheet" href="/styles.css">

    <!-- Open Graph Meta Tags -->
    <meta property="og:site_name" content="{SITE_NAME}">
    <meta property="og:title" content="{safe_title}">
    <meta property="og:description" content="{safe_desc}">
    <meta property="og:image" content="{safe_img}">
    <meta property="og:url" content="{safe_canonical}">
    <meta property="og:type" content="website">

    <!-- Twitter Card Meta Tags -->
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{safe_title}">
    <meta name="twitter:description" content="{safe_desc}">
    <meta name="twitter:image" content="{safe_img}">

    <!-- Structured Data -->
    <script type="application/ld+json">{serialized_json_ld}</script>
</head>
<body class="static-page">
    <header class="static-topbar">
        <div class="static-topbar-inner">
            <a class="static-brand" href="/">
                <img src="/favicon.svg" alt="" width="24" height="24" class="static-brand-icon" aria-hidden="true">
                <span>{SITE_NAME}</span>
            </a>
            <a class="static-back-link" href="/#{safe_rid}" aria-label="Back to {SITE_NAME}">
                <span aria-hidden="true">&larr;</span>
                <span>All resources</span>
            </a>
        </div>
    </header>

    <main class="container static-page-main">
        <article class="card record-detail-card">
            <div class="record-detail-header">
                <h1 class="record-detail-title">{safe_title}</h1>
                {meta_html}
            </div>

            {actions_html}

            {desc_section_html}

            {tags_html}
        </article>
    </main>

    <footer class="static-page-footer">
        <div class="static-page-footer-inner">
            <p>Curated by the <a href="/">{SITE_NAME}</a> community.</p>
            <a href="{REPO_URL}" target="_blank" rel="noopener noreferrer">Contribute on GitHub</a>
        </div>
    </footer>
</body>
</html>
"""
    return rid, html_content


def generate_record_pages(
    data_file: str | Path | None = None,
    dist_dir: str | Path | None = None,
) -> list[Path]:
    """Generate `<dist_dir>/r/<id>/index.html` for every record in `data.yml`."""
    base_dir = default_base_dir()
    data_path = Path(data_file) if data_file else base_dir / "data.yml"
    out_dist = Path(dist_dir) if dist_dir else base_dir / "dist"
    r_dir = out_dist / "r"

    if not data_path.is_file():
        raise FileNotFoundError(f"data.yml not found: {data_path}")

    data = load_yaml(data_path)
    records = data.get("records") or []
    if not isinstance(records, list):
        raise TypeError(f"Expected 'records' list in {data_path}")

    r_dir.mkdir(parents=True, exist_ok=True)
    resolved_r_dir = r_dir.resolve()
    written: list[Path] = []

    for record in records:
        if not isinstance(record, dict):
            continue
        rid, html_content = render_record_page(record)

        out_dir = (resolved_r_dir / rid).resolve()
        if not out_dir.is_relative_to(resolved_r_dir):
            raise ValueError(f"Record output path escapes r/ directory: {rid!r}")
        out_dir.mkdir(parents=True, exist_ok=True)

        out_file = out_dir / "index.html"
        out_file.write_text(html_content, encoding="utf-8")
        written.append(out_file)

    print(f"[SUCCESS] Generated {len(written)} static resource landing pages in {r_dir}")
    return written


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate per-record static landing pages.")
    parser.add_argument("--data", help="Path to data.yml")
    parser.add_argument("--dist", help="Path to output dist directory")
    args = parser.parse_args(argv)
    generate_record_pages(data_file=args.data, dist_dir=args.dist)


if __name__ == "__main__":
    main()
