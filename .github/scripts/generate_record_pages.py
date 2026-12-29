"""Generate CSP-clean static resource landing pages under `dist/r/<id>/index.html`.

Produces styled, indexable Light+Dark static HTML pages reusing `/styles.css`
with zero inline executable `<script>` tags, full `<meta name="description">`,
`<link rel="canonical">`, Open Graph / Twitter metadata, Schema.org JSON-LD,
sanitized Markdown/HTML descriptions, destination host previews, and a direct
return link to `/#<id>`.

Hardened against path traversal (`^[a-z0-9-]{1,128}$` + `.resolve().is_relative_to()`),
percent-encoded/backslash local image escapes, HTML/attribute XSS (`html.escape` +
allow-listed Markdown/image rendering), unsafe URL schemes/IPs, ReDoS (`CWE-1333`),
malformed URL exceptions, and JSON-LD `</script>` breakout.
"""

from __future__ import annotations

import argparse
import html
import json
import posixpath
import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from issue_parser import default_base_dir
from ruamel.yaml import YAML
from url_utils import validate_public_url

SITE_ORIGIN = "https://awesome-sm-list.xyz"
SITE_NAME = "Awesome Snapmaker List"
REPO_URL = "https://github.com/shurushetr/awesome-snapmaker"
DEFAULT_IMAGE = f"{SITE_ORIGIN}/images/AwesomeList_TopImage.jpg"
RECORD_ID_RE = re.compile(r"^[a-z0-9-]{1,128}$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
CONTROL_OR_WS_RE = re.compile(r"[\x00-\x20\x7f]")
BIDI_CONTROL_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069]")
ALLOWED_IMG_CLASSES: frozenset[str] = frozenset({"float-left", "float-right"})
DIM_RE = re.compile(r"^[0-9]{1,4}$")
MAX_URL_LENGTH = 2048

TAG_DISPLAY_LABELS: dict[str, str] = {
    "ROTARY": "ROTARY ATTACHMENT",
    "CREATE": "MAKE SOMETHING",
}

# Linear-time regexes (zero overlapping quantifiers) to prevent CWE-1333 ReDoS.
_ATX_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+)$")
_UL_ITEM_RE = re.compile(r"^[ \t]*[-*][ \t]+(.+)$")
_OL_ITEM_RE = re.compile(r"^[ \t]*[0-9]+\.[ \t]+(.+)$")
_TABLE_SEP_RE = re.compile(
    r"^\|?[ \t]*:?-{3,}:?(?:[ \t]*\|[ \t]*:?-{3,}:?)+[ \t]*\|?$"
)
_STANDALONE_IMG_RE = re.compile(r"^[ \t]*<img\b[^>]{1,2000}>[ \t]*$", re.IGNORECASE)
_INLINE_TOKEN_RE = re.compile(
    r"(?P<br><br[ \t]*/?>)"
    r"|(?P<img_html><img\b[^>]{1,2000}>)"
    r"|(?P<img_md>!\[(?P<img_alt>[^\]]{0,300})\]\((?P<img_url>[^)\s]{1,2000})(?:[ \t]+\"[^\"]{0,200}\")?\))"
    r"|(?P<link_md>\[(?P<link_text>[^\]]{0,500})\]\((?P<link_url>[^)\s]{0,2000})\))"
    r"|(?P<code>`(?P<code_inner>[^`\n]{1,500})`)"
    r"|(?P<bold>\*\*(?P<bold_inner>[^*\n]{1,500})\*\*)"
    r"|(?P<italic>(?<!\*)\*(?P<italic_inner>[^*\n]{1,500})\*(?!\*))",
    re.IGNORECASE,
)

_EXTERNAL_ICON_SVG = (
    '<svg class="btn-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
    'aria-hidden="true">'
    '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
    '<polyline points="15 3 21 3 21 9"/>'
    '<line x1="10" y1="14" x2="21" y2="3"/>'
    "</svg>"
)


def load_yaml(filepath: Path) -> dict[str, Any]:
    with open(filepath, encoding="utf-8") as f:
        data = YAML(typ="safe").load(f)
    if not isinstance(data, dict):
        raise TypeError(f"Expected YAML mapping in {filepath}")
    return data


def safe_external_url(raw_url: str | None, *, https_only: bool = False) -> str | None:
    """Return a validated public `https://` (or `http://`) URL, failing closed on invalid input."""
    if not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if (
        not cleaned
        or len(cleaned) > MAX_URL_LENGTH
        or CONTROL_OR_WS_RE.search(cleaned)
        or BIDI_CONTROL_RE.search(cleaned)
    ):
        return None
    ok, _ = validate_public_url(cleaned)
    if not ok:
        return None
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None
    if https_only and parsed.scheme.lower() != "https":
        return None
    return cleaned


def _safe_markdown_href(raw_url: str | None) -> str | None:
    if not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if (
        not cleaned
        or len(cleaned) > MAX_URL_LENGTH
        or CONTROL_OR_WS_RE.search(cleaned)
        or BIDI_CONTROL_RE.search(cleaned)
    ):
        return None
    if cleaned.lower().startswith("mailto:") and "<" not in cleaned and ">" not in cleaned:
        return cleaned
    return safe_external_url(cleaned)


def _normalize_local_image_path(raw_url: str) -> str | None:
    """Validate and canonicalize a local `/images/...` path against traversal and escapes."""
    cleaned = raw_url.strip()
    if (
        not cleaned
        or len(cleaned) > MAX_URL_LENGTH
        or CONTROL_OR_WS_RE.search(cleaned)
        or BIDI_CONTROL_RE.search(cleaned)
    ):
        return None
    # Reject query/fragment/backslash/percent-encoding bypasses on local asset paths.
    if any(ch in cleaned for ch in ("\\", "?", "#", "%")):
        return None

    lower = cleaned.lower()
    if lower.startswith("/images/"):
        candidate = cleaned
    elif lower.startswith("./images/"):
        candidate = f"/{cleaned[2:]}"
    elif lower.startswith("images/"):
        candidate = f"/{cleaned}"
    else:
        return None

    # Double-check normalized POSIX segments (including after unquote) remain strictly under /images/.
    decoded = unquote(candidate)
    if decoded != candidate or decoded.startswith("//"):
        return None
    segments = [seg for seg in candidate.split("/") if seg]
    if not segments or segments[0].lower() != "images" or any(seg in (".", "..") for seg in segments):
        return None
    normalized = posixpath.normpath(candidate)
    if not normalized.lower().startswith("/images/") or normalized != candidate:
        return None
    return candidate


def _safe_inline_image_src(raw_url: str | None) -> str | None:
    """Validate an image `src` for inline `<img>` rendering (local `/images/...` or HTTPS)."""
    if not isinstance(raw_url, str):
        return None
    local_path = _normalize_local_image_path(raw_url)
    if local_path is not None:
        return local_path
    # Match `_headers` CSP (`img-src 'self' https: data:`): external images require HTTPS.
    return safe_external_url(raw_url, https_only=True)


def extract_display_host(url: str) -> str:
    """Return a compact, human-readable host preview (stripping leading `www.`)."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return url
    if host.startswith("www.") and len(host) > 4:
        host = host[4:]
    return host or url


def _is_table_separator_line(line: str) -> bool:
    stripped = line.strip()
    return "|" in stripped and _TABLE_SEP_RE.fullmatch(stripped) is not None


def _strip_atx_heading_tail(text: str) -> str:
    """Strip optional CommonMark closing `#` sequence deterministically in linear time."""
    trimmed = text.rstrip(" \t")
    if not trimmed.endswith("#"):
        return trimmed
    without_hashes = trimmed.rstrip("#")
    if not without_hashes or without_hashes[-1] in (" ", "\t"):
        return without_hashes.rstrip(" \t")
    return trimmed


def clean_description(markdown_text: str | None) -> str:
    """Strip Markdown/HTML formatting and truncate cleanly at <= 160 chars for meta/OG descriptions."""
    if not markdown_text:
        return "Awesome Snapmaker Resource"
    # Drop GFM pipe-table separator lines line-by-line (linear time, zero multiline ReDoS).
    raw_lines = str(markdown_text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    filtered = "\n".join(line for line in raw_lines if not _is_table_separator_line(line))

    text = re.sub(r"!\[[^\]]{0,300}\]\([^)]{0,2000}\)", "", filtered)
    text = re.sub(r"<[^<>]{1,2000}>", " ", text)
    text = re.sub(r"\[([^\]]{1,500})\]\([^)]{0,2000}\)", r"\1", text)
    text = re.sub(r"[*_`#]{1,3}", "", text)
    text = text.replace("|", " ")
    text = re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
    if not text:
        return "Awesome Snapmaker Resource"
    if len(text) > 160:
        clipped = text[:157]
        if " " in clipped[100:]:
            clipped = clipped.rsplit(" ", 1)[0]
        return clipped.rstrip(" ,;:-") + "..."
    return text


def _normalize_og_image_url(raw_url: str) -> str:
    local_path = _normalize_local_image_path(raw_url)
    if local_path is not None:
        return f"{SITE_ORIGIN}{local_path}"
    valid = safe_external_url(raw_url, https_only=True)
    return valid or DEFAULT_IMAGE


class _ImgTagParser(HTMLParser):
    """Extract allow-listed attributes from a single `<img ...>` tag."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.attrs: dict[str, str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "img" and self.attrs is None:
            self.attrs = {k.lower(): (v or "") for k, v in attrs}

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def _render_safe_img_attrs(
    src: str | None,
    alt: str = "",
    css_class: str = "",
    width: str = "",
    height: str = "",
) -> tuple[str, bool]:
    """Build an escaped, allow-listed `<img>` tag. Returns `(html, is_floated)`."""
    clean_src = _safe_inline_image_src(src)
    if not clean_src:
        return "", False

    kept_classes = [cls for cls in css_class.split() if cls in ALLOWED_IMG_CLASSES]
    parts = [
        f'<img src="{html.escape(clean_src, quote=True)}"',
        f' alt="{html.escape(alt.strip(), quote=True)}"',
    ]
    if kept_classes:
        parts.append(f' class="{" ".join(kept_classes)}"')
    if width and DIM_RE.fullmatch(width.strip()):
        parts.append(f' width="{width.strip()}"')
    if height and DIM_RE.fullmatch(height.strip()):
        parts.append(f' height="{height.strip()}"')
    parts.append(' loading="lazy" decoding="async">')
    return "".join(parts), bool(kept_classes)


def _render_safe_img_from_raw_tag(raw_tag: str) -> tuple[str, bool]:
    parser = _ImgTagParser()
    parser.feed(raw_tag)
    parser.close()
    if not parser.attrs:
        return "", False
    return _render_safe_img_attrs(
        src=parser.attrs.get("src"),
        alt=parser.attrs.get("alt", ""),
        css_class=parser.attrs.get("class", ""),
        width=parser.attrs.get("width", ""),
        height=parser.attrs.get("height", ""),
    )


def extract_image(markdown_text: str | None) -> str:
    """Extract a safe absolute HTTPS image URL from Markdown or HTML."""
    if not markdown_text:
        return DEFAULT_IMAGE

    text = str(markdown_text)
    img_match = re.search(r"!\[[^\]]{0,300}\]\(([^)]{1,2000})\)", text)
    if img_match:
        parts = img_match.group(1).split()
        if parts:
            return _normalize_og_image_url(parts[0])

    for raw_tag in re.findall(r"<img\b[^>]{1,2000}>", text, re.IGNORECASE):
        parser = _ImgTagParser()
        parser.feed(raw_tag)
        parser.close()
        if parser.attrs and parser.attrs.get("src"):
            return _normalize_og_image_url(parser.attrs["src"])

    return DEFAULT_IMAGE


def _render_inline(text: str) -> str:
    """Safely render inline Markdown (`**bold**`, `*italic*`, `` `code` ``, links, `<br>`, safe `<img>`)."""
    out: list[str] = []
    pos = 0
    for match in _INLINE_TOKEN_RE.finditer(text):
        if match.start() > pos:
            out.append(html.escape(text[pos : match.start()], quote=True))
        pos = match.end()

        if match.group("br") is not None:
            out.append("<br>")
        elif match.group("img_html") is not None:
            img_html, _ = _render_safe_img_from_raw_tag(match.group("img_html"))
            out.append(img_html)
        elif match.group("img_md") is not None:
            img_html, _ = _render_safe_img_attrs(
                src=match.group("img_url"),
                alt=match.group("img_alt") or "",
            )
            out.append(img_html)
        elif match.group("link_md") is not None:
            label = (match.group("link_text") or "").strip()
            raw_href = (match.group("link_url") or "").strip()
            if not label and not raw_href:
                continue
            safe_href = _safe_markdown_href(raw_href)
            escaped_label = html.escape(label or raw_href, quote=True)
            if safe_href:
                out.append(
                    f'<a href="{html.escape(safe_href, quote=True)}" '
                    f'target="_blank" rel="noopener noreferrer">{escaped_label}</a>'
                )
            else:
                out.append(escaped_label)
        elif match.group("code") is not None:
            out.append(f'<code>{html.escape(match.group("code_inner"), quote=True)}</code>')
        elif match.group("bold") is not None:
            out.append(f'<strong>{html.escape(match.group("bold_inner"), quote=True)}</strong>')
        elif match.group("italic") is not None:
            out.append(f'<em>{html.escape(match.group("italic_inner"), quote=True)}</em>')

    if pos < len(text):
        out.append(html.escape(text[pos:], quote=True))
    return "".join(out)


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip().removeprefix("|").removesuffix("|")
    return [cell.strip() for cell in stripped.split("|")]


def _render_table(header_line: str, sep_line: str, body_lines: list[str]) -> str:
    headers = _split_table_row(header_line)
    sep_cells = _split_table_row(sep_line)
    col_count = max(len(headers), len(sep_cells))

    thead_cells = [
        f"<th>{_render_inline(headers[c] if c < len(headers) else '')}</th>"
        for c in range(col_count)
    ]
    tbody_rows: list[str] = []
    for raw_row in body_lines:
        cells = _split_table_row(raw_row)
        rendered = [
            _render_inline(cells[c] if c < len(cells) else "") for c in range(col_count)
        ]
        # Skip completely empty trailing placeholder rows (e.g., `||||[]()|`).
        if not any(cell.strip() for cell in rendered):
            continue
        tds = "".join(f"<td>{cell}</td>" for cell in rendered)
        tbody_rows.append(f"<tr>{tds}</tr>")

    tbody_html = f"<tbody>{''.join(tbody_rows)}</tbody>" if tbody_rows else ""
    return (
        '<div class="table-scroll" tabindex="0" role="region" '
        'aria-label="Resource reference table">'
        f"<table><thead><tr>{''.join(thead_cells)}</tr></thead>{tbody_html}</table>"
        "</div>"
    )


def render_markdown_safe(markdown_text: str | None) -> str:
    """Render a strict, XSS-safe subset of Markdown + allow-listed `<img>` tags."""
    if not markdown_text:
        return ""
    normalized = str(markdown_text).replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    # Normalize ATX heading depths so the shallowest heading in the description
    # always maps to <h2> (preventing WCAG skipped heading levels like h1 -> h5).
    heading_depths = [
        len(m.group(1))
        for raw in lines
        if (m := _ATX_HEADING_RE.match(raw.strip())) is not None
    ]
    min_heading_depth = min(heading_depths) if heading_depths else 1

    blocks: list[str] = []
    i = 0
    total = len(lines)

    while i < total:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # Standalone `<img ...>` line: floated images stay unwrapped to wrap text;
        # non-floated images render inside a `<figure class="record-media">`.
        if _STANDALONE_IMG_RE.match(stripped):
            img_html, is_floated = _render_safe_img_from_raw_tag(stripped)
            if img_html:
                blocks.append(img_html if is_floated else f'<figure class="record-media">{img_html}</figure>')
            i += 1
            continue

        # ATX Headings (normalized so the shallowest description heading becomes `<h2>`).
        heading_match = _ATX_HEADING_RE.match(stripped)
        if heading_match:
            level = min(2 + (len(heading_match.group(1)) - min_heading_depth), 6)
            heading_text = _strip_atx_heading_tail(heading_match.group(2))
            if heading_text:
                blocks.append(f"<h{level}>{_render_inline(heading_text)}</h{level}>")
            i += 1
            continue

        # GFM Pipe Tables.
        if "|" in line and i + 1 < total and _is_table_separator_line(lines[i + 1]):
            header_line = line
            sep_line = lines[i + 1]
            i += 2
            body_lines: list[str] = []
            while i < total and lines[i].strip() and "|" in lines[i]:
                body_lines.append(lines[i])
                i += 1
            blocks.append(_render_table(header_line, sep_line, body_lines))
            continue

        # Unordered Lists.
        ul_match = _UL_ITEM_RE.match(line)
        if ul_match:
            items: list[str] = []
            while i < total:
                m = _UL_ITEM_RE.match(lines[i])
                if not m:
                    break
                items.append(f"<li>{_render_inline(m.group(1).strip())}</li>")
                i += 1
            blocks.append(f"<ul>{''.join(items)}</ul>")
            continue

        # Ordered Lists.
        ol_match = _OL_ITEM_RE.match(line)
        if ol_match:
            items = []
            while i < total:
                m = _OL_ITEM_RE.match(lines[i])
                if not m:
                    break
                items.append(f"<li>{_render_inline(m.group(1).strip())}</li>")
                i += 1
            blocks.append(f"<ol>{''.join(items)}</ol>")
            continue

        # Paragraph (joins consecutive plain lines with spaces, matching marked breaks=false).
        para_lines: list[str] = []
        while i < total:
            cur = lines[i]
            cur_stripped = cur.strip()
            if not cur_stripped:
                break
            if (
                _STANDALONE_IMG_RE.match(cur_stripped)
                or _ATX_HEADING_RE.match(cur_stripped)
                or _UL_ITEM_RE.match(cur)
                or _OL_ITEM_RE.match(cur)
                or ("|" in cur and i + 1 < total and _is_table_separator_line(lines[i + 1]))
            ):
                break
            para_lines.append(cur_stripped)
            i += 1
        if para_lines:
            rendered_para = _render_inline(" ".join(para_lines)).strip()
            if rendered_para:
                blocks.append(f"<p>{rendered_para}</p>")

    return "\n".join(blocks)


def _safe_json_ld(payload: dict[str, Any]) -> str:
    """Serialize JSON-LD safely for embedding inside `<script type="application/ld+json">`."""
    return (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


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

    # Sanitized rich description HTML.
    desc_html_inner = render_markdown_safe(raw_desc)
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
    safe_json_ld = _safe_json_ld(json_ld_payload)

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
    <script type="application/ld+json">{safe_json_ld}</script>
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
