"""Localized and web-relay GitHub Issue body parser.

Parses issue bodies created by any of the 13 localized GitHub Issue Form
templates (`01-submit-resource-en.yml`..`13-submit-resource-zh-hk.yml`) as well
as `source:web` issues emitted by the Cloudflare Pages submission function.
"""

from __future__ import annotations

import glob
import os
import re
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

LANG_RE = re.compile(r"^[a-z]{2}(-[a-z]+)?$")

# Strip ASCII control characters (except \n/\t when allow_newlines=True)
# and Unicode BiDi override/isolate characters.
_BIDI_CHARS_RE = re.compile(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_CTRL_KEEP_NL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CTRL_ALL_RE = re.compile(r"[\x00-\x1f\x7f]")

_SUBMISSION_IDENTIFYING_KEYS: frozenset[str] = frozenset(
    {
        "issue_original_link_label",
        "issue_author_link_label",
        "issue_author_name_label",
        "issue_description_label",
        "issue_machine_type_label",
        "issue_machine_tool_type_label",
        "issue_record_type_label",
    }
)

# Canonical English and `source:web` heading aliases mapped to internal keys.
_STATIC_HEADING_ALIASES: dict[str, str] = {
    "resource title": "issue_title_label",
    "resource description": "issue_description_label",
    "author name": "issue_author_name_label",
    "author link": "issue_author_link_label",
    "content link (original url)": "issue_original_link_label",
    "content link": "issue_original_link_label",
    "difficulty level": "issue_difficulty_label",
    "cost": "issue_cost_label",
    "cost / license": "issue_cost_label",
    "language": "issue_language_label",
    "resource language": "issue_language_label",
    "machine type(s)": "issue_machine_type_label",
    "machine model": "issue_machine_type_label",
    "machine tool type(s)": "issue_machine_tool_type_label",
    "machine tool type": "issue_machine_tool_type_label",
    "record type(s)": "issue_record_type_label",
    "category": "issue_record_type_label",
    "official snapmaker resource?": "issue_official_label",
    "is official snapmaker resource?": "issue_official_label",
    "free tags": "issue_free_tags_label",
    "additional free tags": "issue_free_tags_label",
    "(optional) extra button 1 - label": "issue_extra_btn1_label",
    "(optional) extra button 1 - link": "issue_extra_btn1_link",
}

REVERSE_LABEL_MAP: dict[str, str] | None = None
REVERSE_TAG_MAP: dict[str, str] | None = None
_CACHED_BASE_DIR: str | None = None


def default_base_dir() -> Path:
    """Return the repository root directory relative to this script."""
    return Path(__file__).resolve().parent.parent.parent


def is_valid_lang(lang: str) -> bool:
    """Return True if `lang` matches the strict lowercase locale code allow-list."""
    return isinstance(lang, str) and bool(LANG_RE.fullmatch(lang))


def sanitize_lang_code(lang: str | None, default: str = "en") -> str:
    """Normalize and validate a locale code against `^[a-z]{2}(-[a-z]+)?$`."""
    if not isinstance(lang, str):
        return default
    cleaned = strip_control_and_bidi(lang, allow_newlines=False).strip().lower()
    return cleaned if LANG_RE.fullmatch(cleaned) else default


def resolve_locale_path(locales_dir: str | Path, lang: str) -> Path | None:
    """Resolve `<locales_dir>/<lang>.yml` with strict allow-list and containment check."""
    cleaned = lang.strip().lower() if isinstance(lang, str) else ""
    if not LANG_RE.fullmatch(cleaned):
        return None
    root = Path(locales_dir).resolve()
    candidate = (root / f"{cleaned}.yml").resolve()
    if not candidate.is_relative_to(root):
        return None
    return candidate if candidate.is_file() else None


def strip_control_and_bidi(text: str, *, allow_newlines: bool = True) -> str:
    """Remove ASCII control characters and Unicode BiDi override/isolate controls."""
    if not isinstance(text, str):
        return ""
    cleaned = _BIDI_CHARS_RE.sub("", text)
    if allow_newlines:
        cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
        return _CTRL_KEEP_NL_RE.sub("", cleaned)
    cleaned = _CTRL_ALL_RE.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def reset_reverse_maps() -> None:
    """Clear cached reverse translation maps (used in tests or directory switches)."""
    global REVERSE_LABEL_MAP, REVERSE_TAG_MAP, _CACHED_BASE_DIR
    REVERSE_LABEL_MAP = None
    REVERSE_TAG_MAP = None
    _CACHED_BASE_DIR = None


def _clean_heading_key(raw: str) -> str:
    cleaned = strip_control_and_bidi(raw, allow_newlines=False)
    return cleaned.lower().replace("(*)", "").replace("*", "").strip()


def build_reverse_maps(base_dir: str | Path | None = None, *, force: bool = False) -> None:
    """Build reverse label and tag lookup tables from `data.yml` and `locales/*.yml`.

    Fails closed by raising on missing or invalid YAML so callers never silently
    accept unparsed submissions.
    """
    global REVERSE_LABEL_MAP, REVERSE_TAG_MAP, _CACHED_BASE_DIR

    resolved_base = str(Path(base_dir).resolve() if base_dir else default_base_dir())
    if not force and REVERSE_LABEL_MAP is not None and _CACHED_BASE_DIR == resolved_base:
        return

    yaml = YAML(typ="safe")
    rev_label: dict[str, str] = dict(_STATIC_HEADING_ALIASES)
    rev_tag: dict[str, str] = {}

    data_yml_path = os.path.join(resolved_base, "data.yml")
    locales_dir = os.path.join(resolved_base, "locales")

    with open(data_yml_path, encoding="utf-8") as f:
        data = yaml.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {data_yml_path}")

    allowed_tags: list[str] = []
    allowed_map = data.get("allowed_tags", {})
    if isinstance(allowed_map, dict):
        for category in (
            "difficulty",
            "cost",
            "language",
            "machine_tool_type",
            "record_type",
            "machine_type",
        ):
            vals = allowed_map.get(category, [])
            if isinstance(vals, list):
                allowed_tags.extend(str(v) for v in vals)

    for locale_path in sorted(glob.glob(os.path.join(locales_dir, "*.yml"))):
        with open(locale_path, encoding="utf-8") as loc_f:
            dic = yaml.load(loc_f)
        if dic is None:
            continue
        if not isinstance(dic, dict):
            raise ValueError(f"Expected YAML mapping in {locale_path}")

        for key, val in dic.items():
            if not isinstance(key, str) or not isinstance(val, str):
                continue
            # Index all issue_*_label keys AND issue_extra_btn1_link across all locales.
            if key.startswith("issue_") and (
                key.endswith("_label") or key == "issue_extra_btn1_link"
            ):
                rev_label[_clean_heading_key(val)] = key

        for en_opt in allowed_tags:
            tag_key = f"tag_{en_opt.lower().replace(' ', '_')}"
            translated = dic.get(tag_key)
            if isinstance(translated, str) and translated.strip():
                clean_translated = translated.split(" (")[0].strip()
                rev_tag[clean_translated.lower()] = en_opt
                rev_tag[translated.strip().lower()] = en_opt

        yes_val = dic.get("issue_official_yes")
        if isinstance(yes_val, str) and yes_val.strip():
            rev_tag[yes_val.strip().lower()] = "OFFICIAL"
        no_val = dic.get("issue_official_no")
        if isinstance(no_val, str) and no_val.strip():
            rev_tag[no_val.strip().lower()] = "UNOFFICIAL"

    for en_opt in allowed_tags:
        rev_tag[en_opt.lower()] = en_opt

    REVERSE_LABEL_MAP = rev_label
    REVERSE_TAG_MAP = rev_tag
    _CACHED_BASE_DIR = resolved_base


def map_tags(extracted_list: list[str], base_dir: str | Path | None = None) -> list[str]:
    """Translate localized tag strings back into canonical English `allowed_tags`."""
    return _map_tags_internal(extracted_list, base_dir=base_dir)


def _extract_sections(body: str, rev_label: dict[str, str]) -> dict[str, str]:
    sections: dict[str, str] = {}
    current_raw_label: str | None = None
    aggregated_value: list[str] = []

    for line in body.splitlines():
        match = re.match(r"^###\s+(.+)$", line.strip())
        if match:
            if current_raw_label is not None:
                mapped_key = rev_label.get(current_raw_label, current_raw_label)
                sections[mapped_key] = "\n".join(aggregated_value).strip()
            current_raw_label = _clean_heading_key(match.group(1))
            aggregated_value = []
        elif current_raw_label is not None:
            aggregated_value.append(line)

    if current_raw_label is not None:
        mapped_key = rev_label.get(current_raw_label, current_raw_label)
        sections[mapped_key] = "\n".join(aggregated_value).strip()

    return sections


def _parse_multi_value(value: str, base_dir: str | Path | None = None) -> list[str]:
    if "- [" in value:
        extracted: list[str] = []
        for line in value.splitlines():
            stripped = line.strip()
            if re.match(r"^-\s*\[[xX]\]\s*", stripped):
                item = re.sub(r"^-\s*\[[xX]\]\s*", "", stripped).strip()
                if item:
                    extracted.append(item)
        return _map_tags_internal(extracted, base_dir=base_dir)
    items = [x.strip() for x in value.split(",") if x.strip()]
    return _map_tags_internal(items, base_dir=base_dir)


def _map_tags_internal(extracted_list: list[str], base_dir: str | Path | None = None) -> list[str]:
    build_reverse_maps(base_dir=base_dir)
    tag_map = REVERSE_TAG_MAP or {}
    mapped: list[str] = []
    for item in extracted_list:
        clean_item = strip_control_and_bidi(item, allow_newlines=False).strip()
        if not clean_item:
            continue
        mapped.append(tag_map.get(clean_item.lower(), clean_item))
    return mapped


def has_submission_headers(body: str, base_dir: str | Path | None = None) -> bool:
    """Return True if `body` contains recognized localized or web submission headings."""
    if not isinstance(body, str) or not body.strip():
        return False
    build_reverse_maps(base_dir=base_dir)
    rev_label = REVERSE_LABEL_MAP or {}
    sections = _extract_sections(body, rev_label)
    if any(k.startswith("issue_modify_") for k in sections):
        return False
    return any(k in _SUBMISSION_IDENTIFYING_KEYS for k in sections)


def parse_issue_body(body: str, base_dir: str | Path | None = None) -> dict[str, Any]:
    """Parse a GitHub Issue body from any localized template or `source:web` relay."""
    if not isinstance(body, str) or not body.strip():
        return {}

    build_reverse_maps(base_dir=base_dir)
    rev_label = REVERSE_LABEL_MAP or {}
    sections = _extract_sections(body, rev_label)

    record: dict[str, Any] = {}
    extra_buttons_dict: dict[str, dict[str, str]] = {}

    for label, raw_value in sections.items():
        raw_clean = strip_control_and_bidi(raw_value, allow_newlines=True).strip()
        if not raw_clean or raw_clean == "_No response_":
            continue

        single_line = strip_control_and_bidi(raw_value, allow_newlines=False).strip()

        if label == "issue_title_label":
            record["title"] = single_line
        elif label == "issue_description_label" or "description" in label:
            desc = raw_clean
            if len(desc) > 500:
                desc = desc[:500] + "..."
            record["description"] = desc
        elif label == "issue_author_name_label" or "author name" in label:
            record["author_name"] = single_line
        elif label == "issue_author_link_label" or "author link" in label:
            record["author_link"] = single_line
        elif label == "issue_original_link_label" or "content link" in label:
            record["original_link"] = single_line
        elif label == "issue_difficulty_label" or "difficulty" in label:
            if single_line and single_line.upper() not in ("N/A", "NONE"):
                mapped = _map_tags_internal([single_line], base_dir=base_dir)
                if mapped:
                    record["difficulty"] = mapped[0]
        elif label == "issue_cost_label" or "cost" in label:
            if single_line and single_line.upper() not in ("N/A", "NONE"):
                mapped = _map_tags_internal([single_line], base_dir=base_dir)
                if mapped:
                    record["cost"] = mapped[0]
        elif label == "issue_language_label" or "language" in label:
            if single_line and single_line.upper() not in ("N/A", "NONE"):
                mapped_langs = _parse_multi_value(raw_clean, base_dir=base_dir)
                if mapped_langs:
                    record["language"] = mapped_langs[0]
        elif label == "issue_machine_type_label" or "machine type" in label or label == "machine model":
            record["machine_type"] = _parse_multi_value(raw_clean, base_dir=base_dir)
        elif label == "issue_machine_tool_type_label" or "machine tool type" in label:
            record["machine_tool"] = _parse_multi_value(raw_clean, base_dir=base_dir)
        elif label == "issue_record_type_label" or "record type" in label or label == "category":
            record["record_type"] = _parse_multi_value(raw_clean, base_dir=base_dir)
        elif (
            label == "issue_official_label"
            or "official snapmaker resource" in label
            or "official flag" in label
        ):
            extracted = _map_tags_internal([single_line], base_dir=base_dir)
            if extracted and extracted[0] == "OFFICIAL":
                record["official_flag"] = ["OFFICIAL"]
            elif extracted and extracted[0] == "UNOFFICIAL":
                record["official_flag"] = ["UNOFFICIAL"]
            else:
                val = single_line.lower().strip()
                record["official_flag"] = (
                    ["OFFICIAL"] if val in ("yes", "true", "1") else ["UNOFFICIAL"]
                )
        elif label == "issue_free_tags_label" or "free tags" in label:
            record["free_tags"] = [
                strip_control_and_bidi(x, allow_newlines=False).strip()
                for x in single_line.split(",")
                if strip_control_and_bidi(x, allow_newlines=False).strip()
            ]
        elif label == "issue_extra_btn1_label" or re.search(
            r"extra button (\d+)\s*-\s*label", label
        ):
            btn_match = re.search(r"extra button (\d+)\s*-\s*label", label)
            idx = btn_match.group(1) if btn_match else "1"
            extra_buttons_dict.setdefault(idx, {})["label"] = single_line
        elif label == "issue_extra_btn1_link" or re.search(
            r"extra button (\d+)\s*-\s*link", label
        ):
            btn_match = re.search(r"extra button (\d+)\s*-\s*link", label)
            idx = btn_match.group(1) if btn_match else "1"
            extra_buttons_dict.setdefault(idx, {})["link"] = single_line

    if extra_buttons_dict:
        extra_buttons: list[dict[str, str]] = []
        for idx in sorted(extra_buttons_dict.keys(), key=int):
            btn = extra_buttons_dict[idx]
            if btn.get("label") and btn.get("link"):
                extra_buttons.append({"label": btn["label"], "link": btn["link"]})
        if extra_buttons:
            record["extra_buttons"] = extra_buttons

    return record
