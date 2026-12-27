"""Generate per-record Open Graph redirect pages under `dist/r/<id>/index.html`.

Hardened against path traversal, HTML attribute injection, and inline `<script>`
breakout: validates every record ID strictly against `^[a-z0-9-]+$`, enforces
`.resolve().is_relative_to(r_dir)` containment, HTML-escapes all metadata,
converts relative `images/...` paths to absolute HTTPS URLs, and serializes the
redirect target safely via `json.dumps()`.
"""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from issue_parser import default_base_dir

SITE_ORIGIN = "https://awesome-sm-list.xyz"
DEFAULT_IMAGE = f"{SITE_ORIGIN}/images/AwesomeList_TopImage.jpg"
RECORD_ID_RE = re.compile(r"^[a-z0-9-]+$")


def load_yaml(filepath: Path) -> dict[str, Any]:
    with open(filepath, encoding="utf-8") as f:
        data = YAML(typ="safe").load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {filepath}")
    return data


def clean_description(markdown_text: str | None) -> str:
    """Strip Markdown/HTML formatting and truncate to 160 chars for OG descriptions."""
    if not markdown_text:
        return "Awesome Snapmaker Resource"
    text = re.sub(r"!\[.*?\]\((.*?)\)", "", str(markdown_text))
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"[\*_]{1,3}([^\*_]+)[\*_]{1,3}", r"\1", text)
    text = re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
    if not text:
        return "Awesome Snapmaker Resource"
    if len(text) > 160:
        return text[:157] + "..."
    return text


def _normalize_og_image_url(raw_url: str) -> str:
    cleaned = raw_url.strip()
    if not cleaned:
        return DEFAULT_IMAGE

    lower = cleaned.lower()
    if lower.startswith(("https://", "http://")):
        return cleaned
    if lower.startswith("/images/"):
        return f"{SITE_ORIGIN}{cleaned}"
    if lower.startswith("./images/"):
        return f"{SITE_ORIGIN}/{cleaned[2:]}"
    if lower.startswith("images/"):
        return f"{SITE_ORIGIN}/{cleaned}"
    return DEFAULT_IMAGE


def extract_image(markdown_text: str | None) -> str:
    """Extract a safe absolute HTTPS/HTTP image URL from Markdown or HTML."""
    if not markdown_text:
        return DEFAULT_IMAGE

    text = str(markdown_text)
    img_match = re.search(r"!\[.*?\]\((.*?)\)", text)
    if img_match:
        parts = img_match.group(1).split()
        if parts:
            return _normalize_og_image_url(parts[0])

    html_match = re.search(r'<img[^>]+src=["\'](.*?)["\']', text, re.IGNORECASE)
    if html_match:
        return _normalize_og_image_url(html_match.group(1))

    return DEFAULT_IMAGE


def _safe_js_string(value: str) -> str:
    """Serialize a string as a JSON literal safe for embedding inside `<script>`."""
    return (
        json.dumps(value)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_record_page(record: dict[str, Any]) -> tuple[str, str]:
    """Validate `record['id']` and render its OG redirect HTML document."""
    rid = str(record.get("id") or "")
    if not RECORD_ID_RE.fullmatch(rid):
        raise ValueError(f"Invalid record id {rid!r}; must match ^[a-z0-9-]+$")

    title = str(record.get("title") or "Unknown Resource")
    raw_desc = record.get("description") or ""
    clean_desc = clean_description(str(raw_desc))
    img_url = extract_image(str(raw_desc))

    safe_title = html.escape(title, quote=True)
    safe_desc = html.escape(clean_desc, quote=True)
    safe_img = html.escape(img_url, quote=True)
    safe_rid = html.escape(rid, quote=True)
    safe_og_url = html.escape(f"{SITE_ORIGIN}/r/{rid}/", quote=True)
    js_redirect_target = _safe_js_string(f"/#{rid}")

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{safe_title} - Awesome Snapmaker List</title>

    <!-- Open Graph Meta Tags -->
    <meta property="og:title" content="{safe_title}">
    <meta property="og:description" content="{safe_desc}">
    <meta property="og:image" content="{safe_img}">
    <meta property="og:url" content="{safe_og_url}">
    <meta property="og:type" content="website">

    <!-- Twitter Card Meta Tags -->
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{safe_title}">
    <meta name="twitter:description" content="{safe_desc}">
    <meta name="twitter:image" content="{safe_img}">
</head>
<body>
    <p>Redirecting to <a href="/#{safe_rid}">{safe_title}</a>...</p>
    <script>
        window.location.replace({js_redirect_target});
    </script>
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
        raise ValueError(f"Expected 'records' list in {data_path}")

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

    print(f"[SUCCESS] Generated {len(written)} Open Graph redirect pages in {r_dir}")
    return written


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate per-record OG redirect pages.")
    parser.add_argument("--data", help="Path to data.yml")
    parser.add_argument("--dist", help="Path to output dist directory")
    args = parser.parse_args(argv)
    generate_record_pages(data_file=args.data, dist_dir=args.dist)


if __name__ == "__main__":
    main()
