#!/usr/bin/env python3
"""Extract validated recipe icons from a NeuroDesk/neurocontainers checkout.

Reads top-level ``icon:`` data URIs (PNG or SVG) from ``recipes/*/build.yaml``
(or ``build.yml``), validates payloads (including full PNG chunk/CRC integrity),
skips 1x1 dummy PNGs and placeholder icons (the one in ``recipes/template`` and
those in ``PLACEHOLDER_SHA256``), and writes one icon file per recipe shared by
variant and release aliases via ``index.json``.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import zlib

import yaml

DATA_URI_RE = re.compile(
    r"^data:image/(?P<media_type>png|svg\+xml);base64,(?P<payload>[A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)
SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MIN_PNG_DIMENSION = 8
MAX_ICON_BYTES = 512 * 1024
# Stock images that recipes of unrelated tools carry in place of a logo. Tools
# that share a real logo (spm12 and spm12bi) are not listed.
PLACEHOLDER_SHA256 = {
    "a6d3eb31587afe9de84077fb5921c0e3b38040cb3fc4419c7d750c97426d4f7a",  # teal dots: pyem, kul-vbg
}


def _validate_png(data: bytes) -> bool:
    if len(data) < 33 or len(data) > MAX_ICON_BYTES or not data.startswith(PNG_MAGIC):
        return False
    pos = len(PNG_MAGIC)
    width = height = 0
    saw_ihdr = False
    saw_iend = False
    while pos < len(data):
        if pos + 8 > len(data):
            return False
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        if pos + 12 + length > len(data):
            return False
        cdata = data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        if (zlib.crc32(ctype + cdata) & 0xFFFFFFFF) != crc:
            return False
        if not saw_ihdr:
            if ctype != b"IHDR" or length != 13:
                return False
            width, height = struct.unpack(">II", cdata[:8])
            saw_ihdr = True
        pos += 12 + length
        if ctype == b"IEND":
            saw_iend = True
            break
    return saw_ihdr and saw_iend and width > 0 and height > 0 and max(width, height) >= MIN_PNG_DIMENSION


def _validate_svg(data: bytes) -> bool:
    if not data or len(data) > MAX_ICON_BYTES:
        return False
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return "<svg" in text.lower()


def _decode_icon(icon_value: object, recipe_dir: Path) -> tuple[str, bytes] | None:
    if not isinstance(icon_value, str):
        return None
    icon_value = icon_value.strip()
    if not icon_value:
        return None
    match = DATA_URI_RE.match(icon_value)
    if match:
        media_type = match.group("media_type").lower()
        try:
            raw = base64.b64decode("".join(match.group("payload").split()), validate=True)
        except (binascii.Error, ValueError):
            return None
        if media_type == "png":
            return ("png", raw) if _validate_png(raw) else None
        if media_type == "svg+xml":
            return ("svg", raw) if _validate_svg(raw) else None
        return None

    # Allow a regular file sitting directly inside the recipe directory (e.g. icon.svg).
    if "/" not in icon_value and "\\" not in icon_value and SAFE_SLUG_RE.fullmatch(icon_value):
        candidate = recipe_dir / icon_value
        if candidate.is_file() and not candidate.is_symlink():
            raw = candidate.read_bytes()
            suffix = candidate.suffix.lower()
            if suffix == ".png" and _validate_png(raw):
                return ("png", raw)
            if suffix == ".svg" and _validate_svg(raw):
                return ("svg", raw)
    return None


def _load_build_yaml(path: Path) -> dict | None:
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, yaml.YAMLError):
        return None
    return doc if isinstance(doc, dict) else None


def _iter_build_files(recipes_dir: Path) -> list[Path]:
    files: dict[str, Path] = {}
    for pattern in ("*/build.yml", "*/build.yaml"):
        for path in sorted(recipes_dir.glob(pattern)):
            if path.is_file() and not path.is_symlink():
                files[path.parent.name] = path
    return [files[name] for name in sorted(files)]


def _template_icon_bytes(recipes_dir: Path) -> bytes | None:
    for name in ("build.yaml", "build.yml"):
        candidate = recipes_dir / "template" / name
        if candidate.is_file() and not candidate.is_symlink():
            doc = _load_build_yaml(candidate)
            if doc is not None:
                decoded = _decode_icon(doc.get("icon"), candidate.parent)
                if decoded is not None:
                    return decoded[1]
    return None


def extract_icons(source_dir: Path, out_dir: Path, *, commit: str = "", manifest_path: Path | None = None) -> dict:
    recipes_dir = source_dir / "recipes"
    if not recipes_dir.is_dir():
        raise FileNotFoundError(f"recipes directory not found: {recipes_dir}")

    out_dir.mkdir(parents=True, exist_ok=True)
    template_bytes = _template_icon_bytes(recipes_dir)
    index: dict[str, str] = {}
    recipe_files: dict[str, str] = {}
    pending_aliases: list[tuple[str, str]] = []
    recipe_count = 0
    skipped: dict[str, str] = {}

    # Pass 1: extract valid icons and claim every exact recipe slug first so a
    # variant alias on an earlier recipe can never shadow another recipe's own icon.
    for build_file in _iter_build_files(recipes_dir):
        recipe_count += 1
        recipe_name = build_file.parent.name
        slug = recipe_name.lower()
        if not SAFE_SLUG_RE.fullmatch(slug):
            skipped[recipe_name] = "unsafe-slug"
            continue

        doc = _load_build_yaml(build_file)
        if doc is None:
            skipped[recipe_name] = "invalid-yaml"
            continue

        icon_value = doc.get("icon")
        if not icon_value:
            skipped[recipe_name] = "missing-icon"
            continue

        decoded = _decode_icon(icon_value, build_file.parent)
        if decoded is None:
            skipped[recipe_name] = "invalid-or-corrupt-icon"
            continue

        ext, raw = decoded
        if raw == template_bytes or hashlib.sha256(raw).hexdigest() in PLACEHOLDER_SHA256:
            skipped[recipe_name] = "placeholder"
            continue

        filename = f"{slug}.{ext}"
        (out_dir / filename).write_bytes(raw)
        recipe_files[slug] = filename
        index[slug] = filename

        declared_name = doc.get("name")
        bases = [slug]
        if isinstance(declared_name, str) and declared_name.strip():
            dslug = declared_name.strip().lower()
            if dslug != slug:
                pending_aliases.append((dslug, filename))
                bases.append(dslug)
        variants = doc.get("variants")
        if isinstance(variants, dict):
            for variant in sorted(str(v).strip().lower() for v in variants if str(v).strip()):
                for base in bases:
                    pending_aliases.append((f"{base}_{variant}", filename))

    # Pass 2: add declared-name and variant aliases without overwriting exact recipes.
    for alias, filename in pending_aliases:
        index.setdefault(alias, filename)

    # Pass 3: map release tool names that reference a recipe explicitly.
    releases_dir = source_dir / "releases"
    if releases_dir.is_dir():
        for release_file in sorted(releases_dir.glob("*/*.json")):
            if not release_file.is_file() or release_file.is_symlink():
                continue
            tool_key = release_file.parent.name.lower()
            if tool_key in index:
                continue
            try:
                data = json.loads(release_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            recipe_ref = data.get("recipe")
            if isinstance(recipe_ref, str):
                filename = recipe_files.get(recipe_ref.strip().lower())
                if filename:
                    index[tool_key] = filename

    sorted_index = {k: index[k] for k in sorted(index)}
    index_bytes = (json.dumps(sorted_index, indent=2, sort_keys=True) + "\n").encode("utf-8")
    (out_dir / "index.json").write_bytes(index_bytes)

    digest = hashlib.sha256()
    for name in sorted(recipe_files.values()):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update((out_dir / name).read_bytes())
        digest.update(b"\0")
    digest.update(index_bytes)

    summary = {
        "neurocontainers_commit": commit,
        "recipe_count": recipe_count,
        "icon_count": len(recipe_files),
        "alias_count": len(sorted_index),
        "skipped_count": len(skipped),
        "icons_sha256": digest.hexdigest(),
    }
    if manifest_path is not None:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if skipped:
        by_reason: dict[str, list[str]] = {}
        for recipe_name, reason in sorted(skipped.items()):
            by_reason.setdefault(reason, []).append(recipe_name)
        print("skipped icons:", json.dumps(by_reason, sort_keys=True), file=sys.stderr)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--commit", default="")
    parser.add_argument("--manifest", type=Path, default=None)
    args = parser.parse_args(argv)

    summary = extract_icons(
        args.source,
        args.out,
        commit=args.commit,
        manifest_path=args.manifest,
    )
    if summary["icon_count"] == 0:
        print("extract_icons: no valid icons extracted", file=sys.stderr)
        return 1
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
