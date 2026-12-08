"""AI File Organizer — classify, plan, apply, undo.

Files in a messy folder are classified into categories (images, documents,
audio, ...) using layered heuristics: magic bytes first (a JPEG named .png is
still a JPEG), then extension, filename keywords, and a content keyword scan
for text files. The organizer builds an explicit *plan* — every proposed
action with its reason — then executes it on request, journaling a manifest
so the whole operation can be undone.

CLI:
  python organizer.py scan DIR
  python organizer.py plan DIR --dest ~/Sorted
  python organizer.py apply DIR --dest ~/Sorted [--by-date] [--rename PATTERN]
  python organizer.py undo MANIFEST
"""

import argparse
import json
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

EXTENSION_MAP = {
    ".jpg": "images", ".jpeg": "images", ".png": "images", ".gif": "images",
    ".webp": "images", ".bmp": "images", ".svg": "images", ".heic": "images",
    ".tif": "images", ".tiff": "images",
    ".pdf": "documents", ".doc": "documents", ".docx": "documents", ".txt": "documents",
    ".md": "documents", ".rtf": "documents", ".odt": "documents", ".epub": "documents",
    ".csv": "spreadsheets", ".xls": "spreadsheets", ".xlsx": "spreadsheets", ".ods": "spreadsheets",
    ".ppt": "presentations", ".pptx": "presentations", ".odp": "presentations",
    ".mp3": "audio", ".wav": "audio", ".flac": "audio", ".ogg": "audio", ".m4a": "audio", ".aac": "audio",
    ".mp4": "video", ".mkv": "video", ".avi": "video", ".mov": "video", ".webm": "video",
    ".zip": "archives", ".tar": "archives", ".gz": "archives", ".rar": "archives", ".7z": "archives", ".bz2": "archives", ".xz": "archives",
    ".py": "code", ".js": "code", ".ts": "code", ".java": "code", ".c": "code", ".cpp": "code",
    ".h": "code", ".cs": "code", ".go": "code", ".rs": "code", ".rb": "code", ".php": "code",
    ".html": "code", ".css": "code", ".json": "code", ".sh": "code",
}

# Magic-byte signatures checked before extensions.
MAGIC_RULES = [
    (b"\x89PNG\r\n\x1a\n", "images"),
    (b"\xff\xd8\xff", "images"),
    (b"GIF87a", "images"),
    (b"GIF89a", "images"),
    (b"%PDF-", "documents"),
    (b"ID3", "audio"),
    (b"RIFF", "audio"),  # wav (also avi — extension wins ties below)
]

NAME_KEYWORDS = {
    "screenshot": "images", "screen-capture": "images", "img_": "images", "dsc": "images",
    "invoice": "documents", "receipt": "documents", "resume": "documents",
    "contract": "documents", "report": "documents",
}

CONTENT_KEYWORDS = {
    "invoice": "documents",
    "curriculum vitae": "documents",
    "quarterly report": "documents",
    "meeting notes": "documents",
}


def sniff_magic(path: Path) -> str | None:
    try:
        with path.open("rb") as fh:
            head = fh.read(16)
    except OSError:
        return None
    for signature, category in MAGIC_RULES:
        if head.startswith(signature):
            if signature == b"RIFF" and head[8:12] == b"AVI ":
                return "video"
            return category
    if len(head) >= 8 and head[4:8] == b"ftyp":  # mp4/mov family
        return "video"
    if head.startswith(b"PK\x03\x04"):
        # ZIP container: rely on extension to distinguish docx/xlsx/zip.
        return None
    return None


def classify_file(path: Path) -> dict:
    """Layered classification. Returns category, confidence and the reason."""
    name = path.name.lower()

    magic = sniff_magic(path)
    if magic:
        return {"category": magic, "confidence": 0.98, "reason": "magic bytes"}

    for keyword, category in NAME_KEYWORDS.items():
        if keyword in name:
            return {"category": category, "confidence": 0.80, "reason": f"filename keyword '{keyword}'"}

    ext_category = EXTENSION_MAP.get(path.suffix.lower())
    if ext_category:
        return {"category": ext_category, "confidence": 0.90, "reason": f"extension {path.suffix}"}

    # Content scan for extensionless/unknown text files.
    try:
        text = path.read_bytes()[:8192].decode("utf-8", errors="ignore").lower()
    except OSError:
        text = ""
    if text.strip():
        for keyword, category in CONTENT_KEYWORDS.items():
            if keyword in text:
                return {"category": category, "confidence": 0.70, "reason": f"content keyword '{keyword}'"}
        return {"category": "documents", "confidence": 0.55, "reason": "plain text content"}

    return {"category": "other", "confidence": 0.30, "reason": "no signals"}


def render_name(pattern: str, path: Path, taken: set[str]) -> str:
    """Expand {name} {ext} {date} {counter} tokens, de-conflicting output."""
    stem = path.stem
    date = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
    candidate = (pattern
                 .replace("{name}", stem)
                 .replace("{ext}", path.suffix.lower())
                 .replace("{date}", date))
    dest_name = candidate
    counter = 1
    while dest_name.lower() in taken:
        counter += 1
        base = candidate[:-len(path.suffix)] if path.suffix and candidate.lower().endswith(path.suffix.lower()) else candidate
        dest_name = f"{base}_{counter}{path.suffix.lower()}"
    taken.add(dest_name.lower())
    return dest_name


def build_plan(source: Path, dest_root: Path, by_date: bool = False,
               rename_pattern: str | None = None, recursive: bool = False) -> list[dict]:
    files = sorted(p for p in source.rglob("*") if p.is_file()) if recursive else sorted(p for p in source.iterdir() if p.is_file())
    plan = []
    taken_by_dir: dict[Path, set[str]] = {}
    for path in files:
        verdict = classify_file(path)
        category_dir = dest_root / verdict["category"]
        if by_date:
            stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m")
            category_dir = category_dir / stamp
        taken = taken_by_dir.setdefault(category_dir, set())
        if category_dir.exists():
            taken.update(p.name.lower() for p in category_dir.iterdir())
        if rename_pattern:
            dest_name = render_name(rename_pattern, path, taken)
        else:
            dest_name = path.name
            if dest_name.lower() in taken:
                counter = 1
                while f"{path.stem}_{counter}{path.suffix}".lower() in taken:
                    counter += 1
                dest_name = f"{path.stem}_{counter}{path.suffix}"
                taken.add(dest_name.lower())
        plan.append({
            "src": str(path),
            "dest": str(category_dir / dest_name),
            "category": verdict["category"],
            "confidence": verdict["confidence"],
            "reason": verdict["reason"],
            "action": "move",
        })
    return plan


def apply_plan(plan: list[dict], manifest_path: Path, copy_mode: bool = False) -> dict:
    journal = []
    for entry in plan:
        src = Path(entry["src"])
        dest = Path(entry["dest"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        if copy_mode:
            shutil.copy2(src, dest)
            action = "copy"
        else:
            shutil.move(str(src), str(dest))
            action = "move"
        journal.append({"src": str(src), "dest": str(dest), "action": action})
    manifest = {"created_at": time.time(), "entries": journal}
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def undo_manifest(manifest_path: Path) -> int:
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    undone = 0
    for entry in reversed(manifest["entries"]):
        src, dest = Path(entry["src"]), Path(entry["dest"])
        if entry["action"] == "move":
            if dest.exists():
                src.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dest), str(src))
                undone += 1
        elif entry["action"] == "copy":
            if dest.exists():
                dest.unlink()
                undone += 1
    return undone


def scan_folder(source: Path, recursive: bool = False) -> list[dict]:
    files = sorted(p for p in source.rglob("*") if p.is_file()) if recursive else sorted(p for p in source.iterdir() if p.is_file())
    rows = []
    for path in files:
        verdict = classify_file(path)
        rows.append({
            "name": path.name,
            "category": verdict["category"],
            "confidence": verdict["confidence"],
            "reason": verdict["reason"],
            "size": path.stat().st_size,
        })
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description="Organize a messy folder by category.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scan")
    p.add_argument("directory")
    p.add_argument("--recursive", action="store_true")

    p = sub.add_parser("plan")
    p.add_argument("directory")
    p.add_argument("--dest", required=True)
    p.add_argument("--by-date", action="store_true")
    p.add_argument("--recursive", action="store_true")

    p = sub.add_parser("apply")
    p.add_argument("directory")
    p.add_argument("--dest", required=True)
    p.add_argument("--by-date", action="store_true")
    p.add_argument("--recursive", action="store_true")
    p.add_argument("--copy", action="store_true")
    p.add_argument("--rename")
    p.add_argument("--manifest", default="organizer_manifest.json")

    p = sub.add_parser("undo")
    p.add_argument("manifest")

    args = parser.parse_args(argv)

    if args.command == "scan":
        rows = scan_folder(Path(args.directory), args.recursive)
        for row in rows:
            print(f"{row['category']:<14} {row['confidence']:.2f}  {row['name']}  ({row['reason']})")
        print(f"{len(rows)} file(s) scanned")
        return 0

    if args.command in ("plan", "apply"):
        plan = build_plan(Path(args.directory), Path(args.dest),
                          by_date=args.by_date, rename_pattern=getattr(args, "rename", None),
                          recursive=args.recursive)
        for entry in plan:
            print(f"{entry['category']:<14} {Path(entry['src']).name} -> {entry['dest']}  ({entry['reason']})")
        if args.command == "plan":
            print(f"{len(plan)} file(s) would be organized (dry run)")
            return 0
        manifest = apply_plan(plan, Path(args.manifest), copy_mode=args.copy)
        print(f"applied {len(manifest['entries'])} action(s); manifest: {args.manifest}")
        return 0

    if args.command == "undo":
        print(f"undid {undo_manifest(Path(args.manifest))} action(s)")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
