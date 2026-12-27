"""Post localized merge confirmation comments and close linked submission issues.

Runs after `pending-automated-submissions` is merged into `main`. Enforces
strict `lang` allow-listing, locale path containment, and `check=True` on all
`gh` CLI calls via `gh_utils`.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from ruamel.yaml import YAML

from gh_utils import (
    gh_issue_close,
    gh_issue_comment,
    gh_issue_view_labels,
    validate_issue_number,
)
from issue_parser import default_base_dir, resolve_locale_path, sanitize_lang_code

DEFAULT_MERGED_MSG = (
    "🎉 Your submission has been successfully merged into the directory!"
)


def get_translation(
    lang: str,
    key: str,
    default_en: str = "",
    *,
    locales_dir: str | Path | None = None,
) -> str:
    """Load English + localized merge message with strict path containment."""
    resolved_lang = sanitize_lang_code(lang, default="en")
    loc_root = Path(locales_dir) if locales_dir else default_base_dir() / "locales"

    en_path = resolve_locale_path(loc_root, "en")
    if en_path is None:
        raise FileNotFoundError(f"Base English locale file not found in {loc_root}")

    yaml = YAML(typ="safe")
    with open(en_path, encoding="utf-8") as f:
        en_data = yaml.load(f)
    if not isinstance(en_data, dict):
        raise ValueError(f"Invalid YAML mapping in {en_path}")

    en_str = str(en_data.get(key, default_en))
    if resolved_lang == "en":
        return en_str

    lang_path = resolve_locale_path(loc_root, resolved_lang)
    if lang_path is None:
        return en_str

    with open(lang_path, encoding="utf-8") as f:
        lang_data = yaml.load(f)
    if not isinstance(lang_data, dict):
        raise ValueError(f"Invalid YAML mapping in {lang_path}")

    lang_str = str(lang_data.get(key, en_str))
    if lang_str == en_str:
        return en_str
    return f"{en_str}\n\n---\n\n{lang_str}"


def handle_merged_pr(pr_body: str, *, locales_dir: str | Path | None = None) -> list[int]:
    """Comment on and close every `Closes #N` issue referenced in `pr_body`."""
    if not pr_body:
        print("No PR body provided.")
        return []

    issue_nums = sorted(
        {int(m) for m in re.findall(r"Closes\s+#(\d+)", pr_body, re.IGNORECASE)}
    )
    if not issue_nums:
        print("No related issues found in PR body.")
        return []

    print(f"Found issues: {', '.join(str(n) for n in issue_nums)}")

    closed: list[int] = []
    for num in issue_nums:
        valid_num = validate_issue_number(num)
        lang = "en"
        labels = gh_issue_view_labels(valid_num)
        for lbl in labels:
            if lbl.lower().startswith("lang:"):
                lang = sanitize_lang_code(lbl.split(":", 1)[1], default="en")
                break

        body = get_translation(
            lang,
            "bot_merged",
            DEFAULT_MERGED_MSG,
            locales_dir=locales_dir,
        )
        gh_issue_comment(valid_num, body)
        gh_issue_close(valid_num)
        closed.append(num)
        print(f"Commented and closed issue #{valid_num}")

    return closed


def main() -> None:
    pr_body = os.environ.get("PR_BODY", "")
    handle_merged_pr(pr_body)


if __name__ == "__main__":
    main()
