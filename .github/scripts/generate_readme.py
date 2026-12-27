"""Generate the repository `README.md` dynamically from `data.yml`.

Groups and sorts records by machine category and tool type, generates valid
GitHub-flavored Markdown TOC anchor slugs (stripping `/` and `.` so `J1/J1s`
maps to `#j1j1s`), and defensively normalizes scheme-less or `n/a` URLs.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from issue_parser import default_base_dir

_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*):")


def github_slug(heading: str) -> str:
    """Compute the GitHub-flavored Markdown anchor slug for a heading."""
    lowered = heading.lower().strip()
    stripped = re.sub(r"[^\w\s-]", "", lowered)
    return stripped.replace(" ", "-")


def normalize_readme_url(raw_url: Any) -> str | None:
    """Normalize a URL for safe Markdown linking; return None for `n/a` or unsafe schemes."""
    if raw_url is None:
        return None
    cleaned = str(raw_url).strip()
    if not cleaned or cleaned.lower() in ("n/a", "none", "null", "#"):
        return None

    scheme_match = _SCHEME_RE.match(cleaned)
    if scheme_match:
        scheme = scheme_match.group(1).lower()
        return cleaned if scheme in ("http", "https") else None

    first_segment = cleaned.split("/", 1)[0]
    if "." in first_segment and " " not in cleaned:
        return f"https://{cleaned}"
    return None


def generate_readme(
    data_file: str | Path | None = None,
    output_file: str | Path | None = None,
) -> Path:
    """Render `README.md` from `data.yml`."""
    base_dir = default_base_dir()
    data_path = Path(data_file) if data_file else base_dir / "data.yml"
    out_path = Path(output_file) if output_file else base_dir / "README.md"

    with open(data_path, encoding="utf-8") as f:
        data = YAML(typ="safe").load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {data_path}")

    info = data.get("project_info") or {}
    records = list(data.get("records") or [])
    records.sort(key=lambda x: str(x.get("date_added", "")), reverse=True)

    categorized: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        tags = record.get("tags") or {}
        machines = tags.get("machine_type") or ["Uncategorized"]
        tools = tags.get("machine_tool_type") or ["General"]

        for machine in machines:
            categorized.setdefault(machine, {})
            for tool in tools:
                categorized[machine].setdefault(tool, []).append(record)

    author_name = info.get("author_name", "Author")
    author_url = normalize_readme_url(info.get("author_link"))
    site_url = normalize_readme_url(info.get("site_url")) or "https://awesome-sm-list.xyz/"
    hero_image = str(info.get("hero_image") or "")

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(f"# {info.get('title', 'Awesome Snapmaker List')}\n\n")
        if hero_image:
            f.write(f"![Hero Image]({hero_image})\n\n")
        f.write(f"{info.get('description', '')}\n\n")
        if author_url:
            f.write(f"Maintained by [{author_name}]({author_url}).\n\n")
        else:
            f.write(f"Maintained by {author_name}.\n\n")
        f.write("---\n\n")

        f.write("## 🌐 Interactive Website\n\n")
        f.write(
            "**This list is best viewed on our interactive web interface with search and filters: "
            f"[View Website]({site_url})**\n\n"
        )
        f.write("---\n\n")

        f.write("## Table of Contents\n")
        for machine in sorted(categorized.keys()):
            f.write(f"- [{machine}](#{github_slug(machine)})\n")
        f.write("\n---\n\n")

        for machine in sorted(categorized.keys()):
            f.write(f"## {machine}\n\n")
            for tool in sorted(categorized[machine].keys()):
                f.write(f"### {tool}\n\n")
                for record in categorized[machine][tool]:
                    title = str(record.get("title") or "Untitled Resource").strip()
                    safe_link = normalize_readme_url(record.get("original_link"))
                    if safe_link:
                        f.write(f"#### [{title}]({safe_link})\n")
                    else:
                        f.write(f"#### {title}\n")

                    if record.get("description"):
                        desc_lines = str(record["description"]).split("\n")
                        quoted_desc = "\n".join(f"> {line}" for line in desc_lines)
                        f.write(f"{quoted_desc}\n\n")

                    f.write(
                        f"**Content Author:** {record.get('author_name')} | "
                        f"**Added:** {record.get('date_added', 'Unknown')}\n\n"
                    )

                    tag_list: list[str] = []
                    if record.get("difficulty") and record.get("difficulty") != "N/A":
                        tag_list.append(str(record["difficulty"]))
                    if record.get("cost") and record.get("cost") != "N/A":
                        tag_list.append(str(record["cost"]))

                    t_dict = record.get("tags") or {}
                    for v_list in t_dict.values():
                        if isinstance(v_list, list):
                            tag_list.extend(
                                str(tag) for tag in v_list if isinstance(tag, (str, int))
                            )

                    if tag_list:
                        f.write(f"**Tags:** {', '.join(tag_list)}\n")

                    f.write("\n---\n\n")

    print(f"Generated {out_path}")
    return out_path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate README.md from data.yml.")
    parser.add_argument("--data", help="Path to data.yml")
    parser.add_argument("--output", help="Path to output README.md")
    args = parser.parse_args(argv)
    generate_readme(data_file=args.data, output_file=args.output)


if __name__ == "__main__":
    main()
