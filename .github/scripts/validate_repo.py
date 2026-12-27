"""Blocking repository validator for `data.yml`, `locales/*.yml`, and public hygiene.

Runs in CI on every PR and push to enforce:
1. `data.yml`: valid YAML, unique slug IDs (`^[a-z0-9-]+$`), `allowed_tags`
   membership, valid public `https?://` URLs (zero scheme-less/executable/private
   URLs), zero normalized duplicate `original_link`s, and zero relative `images/`
   paths.
2. `locales/*.yml`: valid YAML, lowercase locale filenames, 100% key parity with
   `en.yml`, zero `Lorem ipsum`, and zero dangerous raw HTML/script payloads.
3. Public-repo cleanliness: forbids local agent/scratch artifacts, local home/
   workspace paths, private RFC 1918 IPv4 addresses, internal domains, and
   internal automation commit trailers.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from issue_parser import default_base_dir, is_valid_lang
from url_utils import normalize_url, validate_public_url

RECORD_ID_RE = re.compile(r"^[a-z0-9-]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RELATIVE_IMAGE_RE = re.compile(
    r"""(?:src\s*=\s*["']|\(\s*)(?:\./)?images/""",
    re.IGNORECASE,
)

DANGEROUS_LOCALE_HTML_RE = re.compile(
    r"(?:<\s*/?\s*(?:script|iframe|object|embed|svg|style|link|meta|base|form|img)\b"
    r"|\bon[a-z]+\s*="
    r"|\bjavascript\s*:"
    r"|\bvbscript\s*:"
    r"|data\s*:\s*text/html)",
    re.IGNORECASE,
)

FORBIDDEN_PATH_PARTS: frozenset[str] = frozenset(
    {".agents", "AGENTS.md", "GEMINI.md", "CLAUDE.md", ".scratch", ".opencode"}
)

SKIP_SCAN_DIRS: frozenset[str] = frozenset(
    {".git", "dist", "node_modules", "__pycache__", ".pytest_cache", ".wrangler"}
)

BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".webp",
        ".ico",
        ".pdf",
        ".zip",
        ".7z",
        ".stl",
        ".dwg",
        ".f3d",
        ".mch",
        ".pyc",
        ".woff",
        ".woff2",
    }
)

# Generic hygiene patterns that detect local/private leaks without embedding any
# personal usernames, local workspace names, or private domains in public source.
PUBLIC_HYGIENE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "local home directory path",
        re.compile(
            r"(?:/home/[A-Za-z0-9._-]+/|/Users/[A-Za-z0-9._-]+/|[A-Za-z]:\\Users\\[A-Za-z0-9._-]+\\)"
        ),
    ),
    (
        "local agent workspace path",
        re.compile(r"(?<![A-Za-z0-9-])(?:[a-z]{2,8}-)?workspaces/"),
    ),
    (
        "private RFC 1918 IPv4 address",
        re.compile(
            r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
            r"|192\.168\.\d{1,3}\.\d{1,3}"
            r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
        ),
    ),
    (
        "private/internal domain suffix",
        re.compile(r"\b[a-z0-9-]+\.(?:local|internal|lan|home\.arpa)\b", re.IGNORECASE),
    ),
    (
        "internal automation trailer",
        re.compile(r"(?m)^[A-Z]{2,5}-(?:Agent|Session|Model|Trace|Task|Run|Tool|Conv):"),
    ),
)


def validate_data_yml(root: Path) -> list[str]:
    """Validate `data.yml` structure, IDs, tags, URLs, duplicates, and image paths."""
    errors: list[str] = []
    data_path = root / "data.yml"
    if not data_path.is_file():
        return [f"Missing required file: {data_path}"]

    try:
        data = YAML(typ="safe").load(data_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"data.yml failed YAML parsing: {exc}"]

    if not isinstance(data, dict):
        return ["data.yml root must be a YAML mapping"]

    info = data.get("project_info")
    if not isinstance(info, dict):
        errors.append("data.yml missing 'project_info' mapping")
    else:
        hero = str(info.get("hero_image") or "")
        if hero and RELATIVE_IMAGE_RE.search(f'src="{hero}"'):
            errors.append(
                f"data.yml project_info.hero_image uses relative path {hero!r}; "
                "use root-relative /images/... or https://..."
            )

    allowed_tags = data.get("allowed_tags")
    if not isinstance(allowed_tags, dict):
        errors.append("data.yml missing 'allowed_tags' mapping")
        allowed_tags = {}

    records = data.get("records")
    if not isinstance(records, list) or not records:
        errors.append("data.yml 'records' must be a non-empty list")
        return errors

    seen_ids: set[str] = set()
    seen_urls: dict[str, str] = {}

    for idx, rec in enumerate(records, start=1):
        if not isinstance(rec, dict):
            errors.append(f"data.yml record #{idx} is not a mapping")
            continue

        rid = str(rec.get("id") or "")
        label = rid or f"record#{idx}"

        if not RECORD_ID_RE.fullmatch(rid):
            errors.append(f"data.yml [{label}]: invalid id {rid!r} (must match ^[a-z0-9-]+$)")
        elif rid in seen_ids:
            errors.append(f"data.yml [{label}]: duplicate id '{rid}'")
        else:
            seen_ids.add(rid)

        if not str(rec.get("title") or "").strip():
            errors.append(f"data.yml [{label}]: missing title")

        date_added = str(rec.get("date_added") or "")
        if not DATE_RE.fullmatch(date_added):
            errors.append(f"data.yml [{label}]: invalid date_added {date_added!r}")

        orig = rec.get("original_link")
        if not isinstance(orig, str) or not orig.strip():
            errors.append(f"data.yml [{label}]: missing original_link")
        else:
            ok, msg = validate_public_url(orig)
            if not ok:
                errors.append(f"data.yml [{label}]: invalid original_link {orig!r}: {msg}")
            else:
                norm = normalize_url(orig)
                if norm in seen_urls:
                    errors.append(
                        f"data.yml [{label}]: duplicate normalized original_link {orig!r} "
                        f"(already used by '{seen_urls[norm]}')"
                    )
                elif norm:
                    seen_urls[norm] = label

        author_link = rec.get("author_link")
        if author_link is not None and str(author_link).strip():
            ok, msg = validate_public_url(str(author_link))
            if not ok:
                errors.append(
                    f"data.yml [{label}]: invalid author_link {author_link!r}: {msg}"
                )

        for b_idx, btn in enumerate(rec.get("extra_buttons") or [], start=1):
            if not isinstance(btn, dict):
                errors.append(f"data.yml [{label}]: extra_buttons[{b_idx}] must be a mapping")
                continue
            b_link = str(btn.get("link") or "")
            ok, msg = validate_public_url(b_link)
            if not ok:
                errors.append(
                    f"data.yml [{label}]: invalid extra_buttons[{b_idx}].link {b_link!r}: {msg}"
                )

        desc = str(rec.get("description") or "")
        if RELATIVE_IMAGE_RE.search(desc):
            errors.append(
                f"data.yml [{label}]: description contains relative 'images/' path; "
                "use root-relative '/images/...' or full 'https://...'"
            )

        # Scalar allowed_tags checks.
        lang_val = rec.get("language")
        allowed_langs = set(allowed_tags.get("language") or [])
        if not isinstance(lang_val, str) or not lang_val.strip():
            errors.append(f"data.yml [{label}]: missing required 'language' field")
        elif allowed_langs and lang_val not in allowed_langs:
            errors.append(f"data.yml [{label}]: language {lang_val!r} not in allowed_tags.language")

        for scalar_field in ("difficulty", "cost"):
            val = rec.get(scalar_field)
            if val is not None:
                allowed = set(allowed_tags.get(scalar_field) or [])
                if not isinstance(val, str) or (allowed and val not in allowed):
                    errors.append(
                        f"data.yml [{label}]: {scalar_field} {val!r} not in "
                        f"allowed_tags.{scalar_field}"
                    )

        tags = rec.get("tags")
        if not isinstance(tags, dict):
            errors.append(f"data.yml [{label}]: missing 'tags' mapping")
            continue

        for list_field in ("machine_type", "machine_tool_type", "record_type", "official_flag"):
            vals = tags.get(list_field)
            if not isinstance(vals, list) or not vals:
                errors.append(f"data.yml [{label}]: tags.{list_field} must be a non-empty list")
                continue
            allowed = set(allowed_tags.get(list_field) or [])
            if allowed:
                invalid = [v for v in vals if v not in allowed]
                if invalid:
                    errors.append(
                        f"data.yml [{label}]: invalid tags.{list_field} value(s): {invalid}"
                    )

    return errors


def validate_locales(root: Path) -> list[str]:
    """Validate `locales/*.yml` YAML syntax, 100% key parity with `en.yml`, and XSS safety."""
    errors: list[str] = []
    locales_dir = root / "locales"
    en_path = locales_dir / "en.yml"
    if not en_path.is_file():
        return [f"Missing base English locale: {en_path}"]

    yaml = YAML(typ="safe")
    try:
        en_data = yaml.load(en_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"locales/en.yml failed YAML parsing: {exc}"]

    if not isinstance(en_data, dict) or not en_data:
        return ["locales/en.yml must be a non-empty YAML mapping"]

    en_keys = set(en_data.keys())

    for locale_file in sorted(locales_dir.glob("*.yml")):
        stem = locale_file.stem
        rel = f"locales/{locale_file.name}"
        if not is_valid_lang(stem):
            errors.append(f"{rel}: locale filename stem {stem!r} must match ^[a-z]{{2}}(-[a-z]+)?$")

        try:
            loc_data = yaml.load(locale_file.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{rel}: failed YAML parsing: {exc}")
            continue

        if not isinstance(loc_data, dict):
            errors.append(f"{rel}: root must be a YAML mapping")
            continue

        loc_keys = set(loc_data.keys())
        missing = sorted(en_keys - loc_keys)
        extra = sorted(loc_keys - en_keys)
        if missing:
            errors.append(f"{rel}: missing {len(missing)} key(s) vs en.yml: {missing[:10]}")
        if extra:
            errors.append(f"{rel}: {len(extra)} extra key(s) not in en.yml: {extra[:10]}")

        for key, val in loc_data.items():
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{rel}: key {key!r} must be a non-empty string")
                continue
            if "lorem ipsum" in val.lower():
                errors.append(f"{rel}: key {key!r} contains placeholder 'Lorem ipsum'")
            if DANGEROUS_LOCALE_HTML_RE.search(val):
                errors.append(f"{rel}: key {key!r} contains dangerous raw HTML/script markup")

    return errors


def _iter_repo_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        rel_parts = path.relative_to(root).parts
        if any(part in SKIP_SCAN_DIRS for part in rel_parts):
            continue
        files.append(path)
    return files


def validate_public_hygiene(root: Path) -> list[str]:
    """Verify the repository contains zero agentic scratch, local paths, or internal leaks."""
    errors: list[str] = []

    for path in _iter_repo_files(root):
        rel = path.relative_to(root)
        for part in rel.parts:
            if part in FORBIDDEN_PATH_PARTS:
                errors.append(f"Forbidden internal/agentic artifact present: {rel.as_posix()}")
                break

        if not path.is_file() or path.suffix.lower() in BINARY_EXTENSIONS:
            continue

        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        # Skip pattern declarations inside validate_repo.py itself.
        if rel.as_posix() == ".github/scripts/validate_repo.py":
            continue

        for desc, pattern in PUBLIC_HYGIENE_PATTERNS:
            match = pattern.search(content)
            if match:
                errors.append(
                    f"Public hygiene violation in {rel.as_posix()}: found {desc} ({match.group(0)!r})"
                )

    return errors


def validate_repository(root: Path | str | None = None) -> list[str]:
    """Run all repository validations and return a list of human-readable errors."""
    repo_root = Path(root).resolve() if root else default_base_dir()
    errors: list[str] = []
    errors.extend(validate_data_yml(repo_root))
    errors.extend(validate_locales(repo_root))
    errors.extend(validate_public_hygiene(repo_root))
    return errors


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Validate data.yml, locales, and repo hygiene.")
    parser.add_argument("--root", help="Repository root directory to validate")
    args = parser.parse_args(argv)

    errors = validate_repository(root=args.root)
    if errors:
        print(f"Repository validation failed with {len(errors)} error(s):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        sys.exit(1)

    print("Repository validation passed with 0 errors.")


if __name__ == "__main__":
    main()
