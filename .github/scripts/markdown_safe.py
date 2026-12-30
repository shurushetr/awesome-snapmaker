"""Shared XSS-, ReDoS-, and path-traversal-hardened Markdown/HTML utilities.

Provides linear-time Markdown rendering (`render_markdown_safe`), plain-text
summary extraction (`clean_description`), safe image URL extraction
(`extract_image`), strict public URL validation (`safe_external_url`),
human-readable host previews (`extract_display_host`), and `<script>`-safe
JSON-LD serialization (`safe_json_ld`).

Shared by `.github/scripts/build_site.py` (pre-compiling `dist/data.json`)
and `.github/scripts/generate_record_pages.py` (static `/r/<id>/` pages).
"""

from __future__ import annotations

import html
import json
import posixpath
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import unquote, urlparse

from url_utils import validate_public_url

SITE_ORIGIN = "https://awesome-sm-list.xyz"
SITE_NAME = "Awesome Snapmaker List"
DEFAULT_IMAGE = f"{SITE_ORIGIN}/images/AwesomeList_TopImage.jpg"
RECORD_ID_RE = re.compile(r"^[a-z0-9-]{1,128}$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
CONTROL_OR_WS_RE = re.compile(r"[\x00-\x20\x7f]")
BIDI_CONTROL_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069]")
ALLOWED_IMG_CLASSES: frozenset[str] = frozenset({"float-left", "float-right"})
DIM_RE = re.compile(r"^[0-9]{1,4}$")
MAX_URL_LENGTH = 2048

# WHY: Linear-time regexes with bounded quantifiers prevent CWE-1333 ReDoS.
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
    r"|(?P<link_md>\[(?P<link_text>[^\]]{0,500})\]\((?P<link_url>[^)\s]{1,2000})\))"
    r"|(?P<code>`(?P<code_inner>[^`\n]{1,500})`)"
    r"|(?P<bold>\*\*(?P<bold_inner>[^*\n]{1,500})\*\*)"
    r"|(?P<italic>(?<!\*)\*(?P<italic_inner>[^*\n]{1,500})\*(?!\*))",
    re.IGNORECASE,
)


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


def safe_markdown_href(raw_url: str | None) -> str | None:
    """Validate a Markdown link href (`https://`, `http://`, or plain `mailto:`)."""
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


def normalize_local_image_path(raw_url: str) -> str | None:
    """Validate and canonicalize a local `/images/...` path against traversal and escapes."""
    cleaned = raw_url.strip()
    if (
        not cleaned
        or len(cleaned) > MAX_URL_LENGTH
        or CONTROL_OR_WS_RE.search(cleaned)
        or BIDI_CONTROL_RE.search(cleaned)
    ):
        return None
    # WHY: Reject query, fragment, backslash, and percent-encoding bypasses on local paths.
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


def safe_inline_image_src(raw_url: str | None) -> str | None:
    """Validate an image `src` for inline `<img>` rendering (local `/images/...` or HTTPS)."""
    if not isinstance(raw_url, str):
        return None
    local_path = normalize_local_image_path(raw_url)
    if local_path is not None:
        return local_path
    # WHY: Match `_headers` CSP (`img-src 'self' https: data:`): remote images require HTTPS.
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
    """Strip Markdown/HTML formatting and truncate cleanly at <= 160 chars for meta/OG tags."""
    if not markdown_text:
        return "Awesome Snapmaker Resource"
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
    local_path = normalize_local_image_path(raw_url)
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
    clean_src = safe_inline_image_src(src)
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
            safe_href = safe_markdown_href(raw_href)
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


def render_markdown_safe(
    markdown_text: str | None,
    *,
    base_heading_level: int = 2,
) -> str:
    """Render a strict, XSS-safe subset of Markdown + allow-listed `<img>` tags.

    Args:
        markdown_text: Raw Markdown/HTML description string from `data.yml`.
        base_heading_level: Minimum HTML heading level (`1..6`, default `2`) for
            the shallowest ATX heading in the description so WCAG heading
            hierarchy is preserved both on `/r/<id>/` (`h2`) and cards (`h4`).
    """
    if not markdown_text:
        return ""
    base_level = max(1, min(6, int(base_heading_level)))
    normalized = str(markdown_text).replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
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
                blocks.append(
                    img_html if is_floated else f'<figure class="record-media">{img_html}</figure>'
                )
            i += 1
            continue

        # ATX Headings normalized against `base_heading_level`.
        heading_match = _ATX_HEADING_RE.match(stripped)
        if heading_match:
            level = min(base_level + (len(heading_match.group(1)) - min_heading_depth), 6)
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


def safe_json_ld(payload: dict[str, Any]) -> str:
    """Serialize JSON-LD safely for embedding inside `<script type="application/ld+json">`."""
    return (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
