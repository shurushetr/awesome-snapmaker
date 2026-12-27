"""Generate `locales/STATUS.md` translation coverage report for PR-based i18n.

Compares every target `locales/<lang>.yml` against the canonical `locales/en.yml`
baseline and produces a progress table plus a per-locale missing/extra key
checklist so community translators can contribute updates directly via GitHub PRs.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from issue_parser import default_base_dir

# Keys whose canonical value legitimately matches English across locales.
SHARED_PROPER_NOUN_KEYS: frozenset[str] = frozenset(
    {
        "ui_title",
        "tag_fdm",
        "tag_cnc",
        "tag_ar",
        "tag_da",
        "tag_de",
        "tag_en",
        "tag_es",
        "tag_fr",
        "tag_he",
        "tag_it",
        "tag_pl",
        "tag_ru",
        "tag_zh-cn",
        "tag_zh-hk",
        "tag_en-pirate",
    }
)


def _load_locale(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        data = YAML(typ="safe").load(f)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {path}")
    return data


def compute_locale_stats(locales_dir: Path) -> tuple[list[str], list[dict[str, Any]]]:
    """Compute translation completeness statistics for every non-EN locale."""
    en_path = locales_dir / "en.yml"
    if not en_path.is_file():
        raise FileNotFoundError(f"Base English locale not found: {en_path}")

    en_data = _load_locale(en_path)
    en_keys = list(en_data.keys())
    en_key_set = set(en_keys)
    total = len(en_keys)

    stats: list[dict[str, Any]] = []
    for loc_file in sorted(locales_dir.glob("*.yml")):
        lang = loc_file.stem.lower()
        if lang == "en":
            continue

        loc_data = _load_locale(loc_file)
        loc_key_set = set(loc_data.keys())

        missing = [
            k
            for k in en_keys
            if k not in loc_data or not isinstance(loc_data[k], str) or not loc_data[k].strip()
        ]
        extra = sorted(loc_key_set - en_key_set)
        same_as_en = [
            k
            for k in en_keys
            if k not in missing
            and k not in SHARED_PROPER_NOUN_KEYS
            and str(loc_data.get(k, "")).strip() == str(en_data.get(k, "")).strip()
        ]
        present = total - len(missing)
        translated = max(0, present - len(same_as_en))
        pct = (present / total * 100.0) if total else 100.0

        stats.append(
            {
                "lang": lang,
                "file": loc_file.name,
                "total": total,
                "present": present,
                "translated": translated,
                "missing": missing,
                "extra": extra,
                "same_as_en": same_as_en,
                "coverage_pct": pct,
            }
        )

    return en_keys, stats


def generate_i18n_status(
    locales_dir: str | Path | None = None,
    output_file: str | Path | None = None,
) -> Path:
    """Write `locales/STATUS.md` summarizing translation progress and missing keys."""
    base_dir = default_base_dir()
    loc_root = Path(locales_dir) if locales_dir else base_dir / "locales"
    out_path = Path(output_file) if output_file else loc_root / "STATUS.md"

    en_keys, stats = compute_locale_stats(loc_root)
    total = len(en_keys)

    lines: list[str] = [
        "# Translation Status",
        "",
        "Translations are maintained directly in this repository via GitHub Pull Requests.",
        f"Baseline (`locales/en.yml`): **{total} keys**.",
        "",
        "## Locale Coverage",
        "",
        "| Locale | File | Key Parity | Translated (Non-EN) | Missing | Extra |",
        "| :--- | :--- | ---: | ---: | ---: | ---: |",
    ]

    for row in stats:
        lines.append(
            f"| `{row['lang']}` | [`{row['file']}`](./{row['file']}) "
            f"| {row['present']}/{row['total']} ({row['coverage_pct']:.1f}%) "
            f"| {row['translated']}/{row['total']} "
            f"| {len(row['missing'])} "
            f"| {len(row['extra'])} |"
        )

    lines.extend(
        [
            "",
            "## Missing / Extra Key Checklist",
            "",
        ]
    )

    any_gaps = False
    for row in stats:
        if not row["missing"] and not row["extra"]:
            continue
        any_gaps = True
        lines.append(f"### `{row['lang']}` (`{row['file']}`)")
        lines.append("")
        if row["missing"]:
            lines.append("**Missing keys:**")
            for k in row["missing"]:
                lines.append(f"- [ ] `{k}`")
            lines.append("")
        if row["extra"]:
            lines.append("**Extra keys (not in `en.yml`):**")
            for k in row["extra"]:
                lines.append(f"- [ ] `{k}`")
            lines.append("")

    if not any_gaps:
        lines.append("All target locales have 100% key parity with `locales/en.yml`.")
        lines.append("")

    lines.extend(
        [
            "## How to Contribute a Translation",
            "",
            "1. Edit an existing `locales/<lang>.yml` file (or copy `locales/en.yml` for a new language).",
            "2. Keep YAML keys identical to `locales/en.yml` and preserve placeholders such as `{link}`.",
            "3. Open a Pull Request on GitHub — CI validates YAML syntax, key parity, and safety automatically.",
            "",
        ]
    )

    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Generated translation status report at {out_path}")
    return out_path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate locales/STATUS.md coverage report.")
    parser.add_argument("--locales-dir", help="Path to locales directory")
    parser.add_argument("--output", help="Path to output Markdown report")
    args = parser.parse_args(argv)
    generate_i18n_status(locales_dir=args.locales_dir, output_file=args.output)


if __name__ == "__main__":
    main()
