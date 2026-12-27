"""Generate localized static HTML shells using a proper HTML DOM rewriter.

Reads `index.html` and each non-English locale YAML under `locales/`, rewriting
`<html lang/dir>`, `<title>`, `<meta>` SEO/OG attributes, relative asset paths,
`data-i18n` element content (safely handling nested child tags), and
`data-i18n-placeholder` attributes with full `html.escape()` protection.
"""

from __future__ import annotations

import argparse
import html
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from issue_parser import default_base_dir, is_valid_lang

SITE_ORIGIN = "https://awesome-sm-list.xyz"
RTL_LANGS: frozenset[str] = frozenset({"ar", "he"})
VOID_ELEMENTS: frozenset[str] = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
RELATIVE_HREF_ASSETS: frozenset[str] = frozenset(
    {"styles.css", "favicon.ico", "favicon.svg", "favicon.png"}
)
RELATIVE_SRC_ASSETS: frozenset[str] = frozenset({"app.js"})


def _load_yaml(filepath: Path) -> dict[str, Any]:
    with open(filepath, encoding="utf-8") as f:
        data = YAML(typ="safe").load(f)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {filepath}")
    return data


def _render_start_tag(tag: str, attrs: list[tuple[str, str | None]], self_closing: bool) -> str:
    parts = [f"<{tag}"]
    for name, val in attrs:
        if val is None:
            parts.append(f" {name}")
        else:
            escaped = html.escape(val, quote=True)
            parts.append(f' {name}="{escaped}"')
    parts.append(" />" if self_closing else ">")
    return "".join(parts)


def _set_attr(attrs: list[tuple[str, str | None]], name: str, value: str) -> list[tuple[str, str | None]]:
    updated: list[tuple[str, str | None]] = []
    replaced = False
    for k, v in attrs:
        if k.lower() == name.lower():
            if not replaced:
                updated.append((k, value))
                replaced = True
        else:
            updated.append((k, v))
    if not replaced:
        updated.append((name, value))
    return updated


class LocalizedHTMLRewriter(HTMLParser):
    """Streaming DOM-aware HTML rewriter for localized static pages."""

    def __init__(self, lang_code: str, translations: dict[str, Any]) -> None:
        super().__init__(convert_charrefs=False)
        self.lang_code = lang_code.lower()
        self.translations = translations
        self.trans_title = str(translations.get("ui_title") or "Awesome Snapmaker List")
        self.trans_desc = str(
            translations.get("ui_subtitle")
            or "A curated list of awesome Snapmaker resources, mods, and guides."
        )
        self.out: list[str] = []
        self._skip_depth: int = 0
        self._in_title: bool = False
        self._localized_meta_injected: bool = False

    def _rewrite_attrs(
        self, tag_lower: str, attrs: list[tuple[str, str | None]]
    ) -> tuple[list[tuple[str, str | None]], bool]:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        modified = False
        new_attrs = list(attrs)

        if tag_lower == "html":
            new_attrs = _set_attr(new_attrs, "lang", self.lang_code)
            dir_val = "rtl" if self.lang_code in RTL_LANGS else "ltr"
            new_attrs = _set_attr(new_attrs, "dir", dir_val)
            modified = True

        elif tag_lower == "link":
            href = attr_map.get("href", "")
            if href in RELATIVE_HREF_ASSETS:
                new_attrs = _set_attr(new_attrs, "href", f"../{href}")
                modified = True

        elif tag_lower == "script":
            src = attr_map.get("src", "")
            if src in RELATIVE_SRC_ASSETS:
                new_attrs = _set_attr(new_attrs, "src", f"../{src}")
                modified = True

        elif tag_lower == "meta":
            meta_name = attr_map.get("name", "").lower()
            meta_prop = attr_map.get("property", "").lower()
            if meta_name == "is-localized":
                self._localized_meta_injected = True
            elif meta_prop == "og:title" or meta_name == "twitter:title":
                new_attrs = _set_attr(new_attrs, "content", self.trans_title)
                modified = True
            elif meta_name in ("description", "twitter:description") or meta_prop == "og:description":
                new_attrs = _set_attr(new_attrs, "content", self.trans_desc)
                modified = True
            elif meta_prop == "og:url":
                new_attrs = _set_attr(new_attrs, "content", f"{SITE_ORIGIN}/{self.lang_code}/")
                modified = True

        ph_key = attr_map.get("data-i18n-placeholder", "")
        if ph_key and ph_key in self.translations:
            new_attrs = _set_attr(new_attrs, "placeholder", str(self.translations[ph_key]))
            modified = True

        return new_attrs, modified

    def _emit_start(
        self, tag: str, attrs: list[tuple[str, str | None]], *, self_closing: bool
    ) -> None:
        tag_lower = tag.lower()
        is_void = self_closing or tag_lower in VOID_ELEMENTS

        if self._skip_depth > 0:
            if not is_void:
                self._skip_depth += 1
            return

        if self._in_title:
            return

        if tag_lower == "title":
            self.out.append(f"<title>{html.escape(self.trans_title)}</title>")
            if not is_void:
                self._in_title = True
            return

        new_attrs, modified = self._rewrite_attrs(tag_lower, attrs)
        raw_start = self.get_starttag_text()
        if modified or raw_start is None:
            self.out.append(_render_start_tag(tag, new_attrs, self_closing))
        else:
            self.out.append(raw_start)

        if tag_lower == "head" and not self._localized_meta_injected:
            self.out.append('\n    <meta name="is-localized" content="true">')
            self._localized_meta_injected = True

        attr_map = {k.lower(): (v or "") for k, v in attrs}
        i18n_key = attr_map.get("data-i18n", "")
        if i18n_key and i18n_key in self.translations and not is_void:
            self.out.append(html.escape(str(self.translations[i18n_key])))
            self._skip_depth = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._emit_start(tag, attrs, self_closing=False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._emit_start(tag, attrs, self_closing=True)

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        if self._in_title:
            if tag_lower == "title":
                self._in_title = False
            return

        if self._skip_depth > 0:
            self._skip_depth -= 1
            if self._skip_depth == 0:
                self.out.append(f"</{tag}>")
            return

        self.out.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and not self._in_title:
            self.out.append(data)

    def handle_entityref(self, name: str) -> None:
        if self._skip_depth == 0 and not self._in_title:
            self.out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if self._skip_depth == 0 and not self._in_title:
            self.out.append(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        if self._skip_depth == 0 and not self._in_title:
            self.out.append(f"<!--{data}-->")

    def handle_decl(self, decl: str) -> None:
        if self._skip_depth == 0 and not self._in_title:
            self.out.append(f"<!{decl}>")

    def handle_pi(self, data: str) -> None:
        if self._skip_depth == 0 and not self._in_title:
            self.out.append(f"<?{data}>")

    def result(self) -> str:
        return "".join(self.out)


def rewrite_localized_html(
    html_template: str, lang_code: str, translations: dict[str, Any]
) -> str:
    """Rewrite an HTML template for `lang_code` with full escaping and DOM awareness."""
    normalized = lang_code.strip().lower()
    if not is_valid_lang(normalized):
        raise ValueError(f"Invalid locale code: {lang_code!r}")
    rewriter = LocalizedHTMLRewriter(normalized, translations)
    rewriter.feed(html_template)
    rewriter.close()
    return rewriter.result()


def generate_pages(
    locales_dir: str | Path | None = None,
    index_file: str | Path | None = None,
    dist_dir: str | Path | None = None,
) -> list[Path]:
    """Generate localized HTML shells under `<dist_dir>/<lang>/index.html`."""
    base_dir = default_base_dir()
    loc_root = Path(locales_dir) if locales_dir else base_dir / "locales"
    idx_path = Path(index_file) if index_file else base_dir / "index.html"
    out_root = Path(dist_dir) if dist_dir else base_dir / "dist"

    if not loc_root.is_dir():
        raise FileNotFoundError(f"Locales directory not found: {loc_root}")

    en_file = loc_root / "en.yml"
    if not en_file.is_file():
        raise FileNotFoundError(f"Base English locale not found: {en_file}")

    en_dict = _load_yaml(en_file)
    html_template = idx_path.read_text(encoding="utf-8")

    out_root.mkdir(parents=True, exist_ok=True)
    resolved_dist = out_root.resolve()
    written: list[Path] = []

    for locale_file in sorted(loc_root.glob("*.yml")):
        lang_code = locale_file.stem.lower()
        if lang_code == "en":
            continue
        if not is_valid_lang(lang_code):
            raise ValueError(f"Invalid locale filename: {locale_file.name}")

        print(f"Generating localized page for: {lang_code}")
        merged = dict(en_dict)
        merged.update(_load_yaml(locale_file))

        lang_html = rewrite_localized_html(html_template, lang_code, merged)

        out_dir = (resolved_dist / lang_code).resolve()
        if not out_dir.is_relative_to(resolved_dist):
            raise ValueError(f"Locale output path escapes dist directory: {lang_code!r}")
        out_dir.mkdir(parents=True, exist_ok=True)

        out_file = out_dir / "index.html"
        out_file.write_text(lang_html, encoding="utf-8")
        written.append(out_file)
        print(f"Saved: {out_file}")

    return written


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate localized static HTML pages.")
    parser.add_argument("--locales-dir", help="Path to locales directory")
    parser.add_argument("--index", help="Path to base index.html")
    parser.add_argument("--dist", help="Path to output dist directory")
    args = parser.parse_args(argv)
    generate_pages(locales_dir=args.locales_dir, index_file=args.index, dist_dir=args.dist)


if __name__ == "__main__":
    main()
