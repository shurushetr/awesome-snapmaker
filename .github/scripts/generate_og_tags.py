"""Inject dynamic Open Graph and Twitter Card meta tags into `index.html`.

Pure-Python replacement for the legacy Node.js `generate_og_tags.js` script.
Reads `project_info` and total record count from `data.yml` and HTML-escapes
every interpolated attribute value.
"""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

from markdown_safe import safe_json_ld
from ruamel.yaml import YAML

DEFAULT_SITE_URL = "https://awesome-sm-list.xyz/"
DEFAULT_OG_IMAGE = "https://awesome-sm-list.xyz/images/AwesomeList_TopImage.jpg"

_OG_BLOCK_RE = re.compile(
    r"\s*<!-- Auto-Generated Open Graph Meta Tags -->[\s\S]*?"
    r"<!-- End Auto-Generated Meta Tags -->\s*"
)
_META_DESC_COUNT_RE = re.compile(r"(A curated list of )[0-9]+( awesome Snapmaker resources)")
_JSON_LD_RE = re.compile(
    r'(<script\s+type="application/ld\+json">)(.*?)(</script>)',
    re.DOTALL | re.IGNORECASE,
)


def default_base_dir() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def build_og_block(title: str, description: str) -> str:
    """Render an HTML-escaped Open Graph and Twitter Card meta tag block."""
    safe_title = html.escape(title, quote=True)
    safe_desc = html.escape(description, quote=True)
    safe_image = html.escape(DEFAULT_OG_IMAGE, quote=True)
    safe_url = html.escape(DEFAULT_SITE_URL, quote=True)

    return (
        "\n    <!-- Auto-Generated Open Graph Meta Tags -->\n"
        f'    <meta property="og:title" content="{safe_title}">\n'
        f'    <meta property="og:description" content="{safe_desc}">\n'
        f'    <meta property="og:image" content="{safe_image}">\n'
        f'    <meta property="og:url" content="{safe_url}">\n'
        '    <meta property="og:type" content="website">\n'
        "\n"
        "    <!-- Twitter Card Meta Tags -->\n"
        '    <meta name="twitter:card" content="summary_large_image">\n'
        f'    <meta name="twitter:title" content="{safe_title}">\n'
        f'    <meta name="twitter:description" content="{safe_desc}">\n'
        f'    <meta name="twitter:image" content="{safe_image}">\n'
        "    <!-- End Auto-Generated Meta Tags -->\n"
        "</head>"
    )


def generate_og_tags(
    data_file: str | Path | None = None,
    index_file: str | Path | None = None,
) -> str:
    """Update `index.html` in place with escaped Open Graph meta tags."""
    base_dir = default_base_dir()
    data_path = Path(data_file) if data_file else base_dir / "data.yml"
    index_path = Path(index_file) if index_file else base_dir / "index.html"

    with open(data_path, encoding="utf-8") as f:
        data = YAML(typ="safe").load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {data_path}")

    info = data.get("project_info") or {}
    if not isinstance(info, dict):
        raise ValueError(f"Expected 'project_info' mapping in {data_path}")

    records = data.get("records") or []
    total_resources = len(records) if isinstance(records, list) else 0

    title = str(info.get("title") or "Awesome Snapmaker List")
    base_desc = str(info.get("description") or "").strip()
    dynamic_description = (
        f"{base_desc} Currently tracking {total_resources} awesome mods, tools, and guides."
        if base_desc
        else f"Currently tracking {total_resources} awesome mods, tools, and guides."
    )

    html_content = index_path.read_text(encoding="utf-8")
    if "</head>" not in html_content:
        raise ValueError(f"Missing closing </head> tag in {index_path}")

    if _OG_BLOCK_RE.search(html_content):
        html_content = _OG_BLOCK_RE.sub(lambda _: "\n", html_content, count=1)

    html_content = _META_DESC_COUNT_RE.sub(
        lambda m: f"{m.group(1)}{total_resources}{m.group(2)}",
        html_content,
        count=1,
    )

    def _refresh_website_json_ld(match: re.Match[str]) -> str:
        try:
            payload = json.loads(match.group(2))
        except json.JSONDecodeError:
            return match.group(0)
        if isinstance(payload, dict) and payload.get("@type") == "WebSite":
            payload["name"] = title
            payload["description"] = dynamic_description
            return f"{match.group(1)}{safe_json_ld(payload)}{match.group(3)}"
        return match.group(0)

    html_content = _JSON_LD_RE.sub(_refresh_website_json_ld, html_content, count=1)

    og_block = build_og_block(title, dynamic_description)
    updated_html = html_content.replace("</head>", og_block, 1)

    index_path.write_text(updated_html, encoding="utf-8")
    print(f"Successfully injected SEO Open Graph meta tags into {index_path}")
    return updated_html


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Inject Open Graph meta tags into index.html.")
    parser.add_argument("--data", help="Path to data.yml")
    parser.add_argument("--index", help="Path to index.html")
    args = parser.parse_args(argv)
    generate_og_tags(data_file=args.data, index_file=args.index)


if __name__ == "__main__":
    main()
