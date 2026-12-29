"""Deterministic Cloudflare Workers Static Assets site builder (`./dist/`).

Copies core web assets (`index.html`, `404.html`, `styles.css`, `app.js`,
`favicon.svg`, `favicon.ico`, optional `_headers`, `data.yml`, `locales/*.yml`,
and strictly the web-rendered subset of `images/`), then invokes
`generate_localized_pages` and `generate_record_pages` directly into `./dist/`.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from generate_localized_pages import generate_pages
from generate_record_pages import generate_record_pages
from issue_parser import default_base_dir

REQUIRED_ROOT_FILES: tuple[str, ...] = (
    "index.html",
    "404.html",
    "styles.css",
    "app.js",
    "data.yml",
    "favicon.svg",
    "favicon.ico",
)
OPTIONAL_ROOT_FILES: tuple[str, ...] = (
    "_headers",
    "favicon.png",
    "robots.txt",
    "sitemap.xml",
)
WEB_IMAGE_FILES: tuple[str, ...] = ("AwesomeList_TopImage.jpg", "Cropped_Lineup.jpg")
WEB_IMAGE_DIRS: tuple[str, ...] = ("Cards_Files",)


def build_site(
    root: str | Path | None = None,
    output_dir: str | Path | None = None,
) -> Path:
    """Build the complete static site deterministically into `output_dir` (default `./dist`)."""
    repo_root = Path(root).resolve() if root else default_base_dir()
    dist_dir = Path(output_dir).resolve() if output_dir else (repo_root / "dist").resolve()

    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)

    for fname in REQUIRED_ROOT_FILES:
        src = repo_root / fname
        if not src.is_file():
            raise FileNotFoundError(f"Required web asset missing: {src}")
        shutil.copy2(src, dist_dir / fname)

    for fname in OPTIONAL_ROOT_FILES:
        src = repo_root / fname
        if src.is_file():
            shutil.copy2(src, dist_dir / fname)

    # Copy ONLY locales/*.yml (excluding screenshots and Markdown reports).
    src_locales = repo_root / "locales"
    if not src_locales.is_dir():
        raise FileNotFoundError(f"Locales directory missing: {src_locales}")
    dst_locales = dist_dir / "locales"
    dst_locales.mkdir(parents=True, exist_ok=True)
    for yml_file in sorted(src_locales.glob("*.yml")):
        shutil.copy2(yml_file, dst_locales / yml_file.name)

    # Copy ONLY web-needed images (skips multi-MB GitHub-linked archives).
    src_images = repo_root / "images"
    dst_images = dist_dir / "images"
    dst_images.mkdir(parents=True, exist_ok=True)
    for img_name in WEB_IMAGE_FILES:
        img_src = src_images / img_name
        if img_src.is_file():
            shutil.copy2(img_src, dst_images / img_name)
    for dir_name in WEB_IMAGE_DIRS:
        dir_src = src_images / dir_name
        if dir_src.is_dir():
            shutil.copytree(dir_src, dst_images / dir_name)

    generate_pages(
        locales_dir=src_locales,
        index_file=repo_root / "index.html",
        dist_dir=dist_dir,
    )
    generate_record_pages(
        data_file=repo_root / "data.yml",
        dist_dir=dist_dir,
    )

    print(f"Built static site deterministically into {dist_dir}")
    return dist_dir


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build Cloudflare Pages site into ./dist.")
    parser.add_argument("--root", help="Repository root directory")
    parser.add_argument("--output", help="Output dist directory (default: <root>/dist)")
    args = parser.parse_args(argv)
    build_site(root=args.root, output_dir=args.output)


if __name__ == "__main__":
    main()
