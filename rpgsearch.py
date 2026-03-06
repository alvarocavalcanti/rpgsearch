#!/usr/bin/env python3
"""RPG Collection Search Tool — indexes and searches PDFs, markdown, and JSON/YAML files."""

import argparse
import gzip
import json
import os
import re
import subprocess
import time
from pathlib import Path

INDEX_VERSION = 1
INDEXABLE_EXTENSIONS = {".pdf", ".md", ".json", ".yaml", ".yml"}
SKIP_PREFIXES = ("_rpgsearch", ".DS_Store")

CONTEXT_CHARS = 200
MAX_SNIPPETS_PER_FILE = 3
MAX_RESULTS = 50


def resolve_paths(args):
    root = Path(args.directory).resolve()
    index_file = root / "_rpgsearch_index.json.gz"
    return root, index_file


def load_index(index_file):
    if not index_file.exists():
        return {"version": INDEX_VERSION, "indexed_at": None, "files": {}}
    with gzip.open(index_file, "rt", encoding="utf-8") as f:
        return json.load(f)


def save_index(index, index_file):
    index["version"] = INDEX_VERSION
    index["indexed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with gzip.open(index_file, "wt", encoding="utf-8") as f:
        json.dump(index, f)


def extract_text_pdf(filepath):
    try:
        result = subprocess.run(
            ["pdftotext", str(filepath), "-"],
            capture_output=True, text=True, timeout=30
        )
        return result.stdout
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""


def extract_text_file(filepath):
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def extract_text(filepath):
    ext = filepath.suffix.lower()
    if ext == ".pdf":
        return extract_text_pdf(filepath)
    return extract_text_file(filepath)


def find_indexable_files(root):
    files = []
    for dirpath, dirs, filenames in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in filenames:
            if any(name.startswith(p) for p in SKIP_PREFIXES):
                continue
            if Path(name).suffix.lower() in INDEXABLE_EXTENSIONS:
                files.append(Path(dirpath) / name)
    return files


def cmd_index(args):
    root, index_file = resolve_paths(args)
    index = load_index(index_file) if not args.full else {"version": INDEX_VERSION, "indexed_at": None, "files": {}}
    existing = index.get("files", {})

    files = find_indexable_files(root)
    indexed = 0
    skipped = 0
    errors = 0

    print(f"Found {len(files)} indexable files in {root}")

    for i, filepath in enumerate(files):
        rel = str(filepath.relative_to(root))
        stat = filepath.stat()
        mtime = stat.st_mtime
        size = stat.st_size

        if rel in existing:
            entry = existing[rel]
            if entry.get("mtime") == mtime and entry.get("size") == size:
                skipped += 1
                continue

        text = extract_text(filepath)
        if text:
            existing[rel] = {"mtime": mtime, "size": size, "text": text}
            indexed += 1
        else:
            errors += 1

        if (indexed + errors) % 100 == 0:
            print(f"  Progress: {i + 1}/{len(files)} files processed, {indexed} indexed, {skipped} skipped...")

    removed = set(existing.keys()) - {str(f.relative_to(root)) for f in files}
    for key in removed:
        del existing[key]

    index["files"] = existing
    print(f"Saving index ({len(existing)} files)...")
    save_index(index, index_file)
    print(f"Done. Indexed: {indexed}, Skipped (unchanged): {skipped}, Errors: {errors}, Removed: {len(removed)}")


def get_snippets(text, pattern, max_snippets=MAX_SNIPPETS_PER_FILE):
    snippets = []
    for match in pattern.finditer(text):
        start = max(0, match.start() - CONTEXT_CHARS)
        end = min(len(text), match.end() + CONTEXT_CHARS)
        snippet = text[start:end].replace("\n", " ").strip()
        if start > 0:
            snippet = "..." + snippet
        if end < len(text):
            snippet = snippet + "..."
        snippets.append(snippet)
        if len(snippets) >= max_snippets:
            break
    return snippets


def cmd_search(args):
    root, index_file = resolve_paths(args)
    index = load_index(index_file)
    if not index["files"]:
        print("Index is empty. Run 'rpgsearch.py index' first.")
        return

    query = args.query
    pattern = re.compile(re.escape(query), re.IGNORECASE)

    results = []
    for rel_path, entry in index["files"].items():
        if args.folder and args.folder.lower() not in rel_path.lower():
            continue
        if args.filetype:
            ext = "." + args.filetype.lstrip(".")
            if not rel_path.lower().endswith(ext.lower()):
                continue

        text = entry.get("text", "")
        matches = list(pattern.finditer(text))
        if matches:
            snippets = get_snippets(text, pattern)
            results.append((len(matches), rel_path, snippets))

    results.sort(key=lambda x: -x[0])

    if not results:
        print(f"No results found for '{query}'.")
        return

    print(f"Found {len(results)} files matching '{query}':\n")
    for count, rel_path, snippets in results[:MAX_RESULTS]:
        print(f"  [{count} matches] {rel_path}")
        for snippet in snippets:
            print(f"    > {snippet}")
        print()


def parse_cr_range(cr_range):
    cr_range = cr_range.strip()

    def parse_cr(s):
        s = s.strip()
        if "/" in s:
            num, den = s.split("/")
            return float(num) / float(den)
        return float(s)

    if "-" in cr_range:
        parts = cr_range.split("-", 1)
        return parse_cr(parts[0]), parse_cr(parts[1])
    if cr_range.endswith("+"):
        return parse_cr(cr_range[:-1]), 9999
    val = parse_cr(cr_range)
    return val, val


def load_monster_dbs(root, db_paths):
    monsters = []
    for rel_path in db_paths:
        full_path = root / rel_path
        if not full_path.exists():
            continue
        with open(full_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            monsters.extend(data)
        elif isinstance(data, dict):
            for val in data.values():
                if isinstance(val, list):
                    monsters.extend(val)
    return monsters


def monster_cr_value(monster):
    cr = monster.get("challenge_rating", monster.get("cr", ""))
    cr_str = str(cr).strip()
    if "/" in cr_str:
        num, den = cr_str.split("/")
        return float(num) / float(den)
    try:
        return float(cr_str)
    except (ValueError, TypeError):
        return -1


def find_monster_dbs(root):
    dbs = []
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            if name == "monsters.json":
                dbs.append(str(Path(dirpath, name).relative_to(root)))
    return dbs


def cmd_monsters(args):
    root, index_file = resolve_paths(args)
    query = args.query
    query_pattern = re.compile(re.escape(query), re.IGNORECASE)
    cr_min, cr_max = parse_cr_range(args.cr) if args.cr else (None, None)

    db_paths = find_monster_dbs(root)
    db_monsters = load_monster_dbs(root, db_paths)
    seen_names = set()
    structured_results = []

    for m in db_monsters:
        if not isinstance(m, dict):
            continue

        name = m.get("name", "")
        searchable = " ".join(str(v) for v in [
            name,
            m.get("desc", ""),
            m.get("type", ""),
            m.get("subtype", ""),
            m.get("actions_json", ""),
            m.get("special_abilities_json", ""),
        ])

        if not query_pattern.search(searchable):
            continue

        if args.type and args.type.lower() not in (m.get("type", "") or "").lower():
            continue

        if args.source and args.source.lower() not in (m.get("document__title", "") or "").lower():
            continue

        cr_val = monster_cr_value(m)
        if cr_min is not None and (cr_val < cr_min or cr_val > cr_max):
            continue

        if name not in seen_names:
            seen_names.add(name)
            structured_results.append(m)

    structured_results.sort(key=lambda m: monster_cr_value(m))

    if structured_results:
        print(f"=== Structured DB Results ({len(structured_results)} matches) ===\n")
        for m in structured_results:
            cr = m.get("challenge_rating", m.get("cr", "?"))
            print(f"  {m.get('name', '?')} | CR {cr} | {m.get('type', '?')} | "
                  f"AC {m.get('armor_class', '?')} HP {m.get('hit_points', '?')} | "
                  f"{m.get('document__title', '?')}")
        print()

    index = load_index(index_file)
    if not index["files"]:
        if not structured_results:
            print("Index is empty. Run 'rpgsearch.py index' first.")
        return

    text_results = []
    for rel_path, entry in index["files"].items():
        if args.source and args.source.lower() not in rel_path.lower():
            continue

        text = entry.get("text", "")
        if not query_pattern.search(text):
            continue

        if cr_min is not None:
            cr_numbers = re.findall(r"(?:CR|Challenge Rating)\s*[:\s]*(\d+(?:/\d+)?)", text, re.IGNORECASE)
            has_cr = False
            for cr_str in cr_numbers:
                try:
                    if "/" in cr_str:
                        num, den = cr_str.split("/")
                        val = float(num) / float(den)
                    else:
                        val = float(cr_str)
                    if cr_min <= val <= cr_max:
                        has_cr = True
                        break
                except ValueError:
                    pass
            if not has_cr:
                continue

        snippets = get_snippets(text, query_pattern)
        matches = len(list(query_pattern.finditer(text)))
        text_results.append((matches, rel_path, snippets))

    text_results.sort(key=lambda x: -x[0])

    if text_results:
        print(f"=== Full-Text Results ({len(text_results)} files) ===\n")
        for count, rel_path, snippets in text_results[:MAX_RESULTS]:
            print(f"  [{count} matches] {rel_path}")
            for snippet in snippets:
                print(f"    > {snippet}")
            print()

    if not structured_results and not text_results:
        print(f"No results found for '{query}'.")


def cmd_adventures(args):
    root, index_file = resolve_paths(args)
    index = load_index(index_file)
    if not index["files"]:
        print("Index is empty. Run 'rpgsearch.py index' first.")
        return

    results = []
    for rel_path, entry in index["files"].items():
        if args.system and args.system.lower() not in rel_path.lower():
            text_lower = entry.get("text", "").lower()
            if args.system.lower() not in text_lower:
                continue

        text = entry.get("text", "")

        if args.query:
            query_pattern = re.compile(re.escape(args.query), re.IGNORECASE)
            if not query_pattern.search(text):
                continue

        if args.level is not None:
            level = args.level
            level_patterns = [
                rf"\b{level}(?:st|nd|rd|th)?[\s-]*level\b",
                rf"\blevel[\s-]*{level}\b",
                rf"\blevels?\s+{level}\b",
                rf"\b{level}-level\b",
            ]
            found = False
            for lp in level_patterns:
                if re.search(lp, text, re.IGNORECASE):
                    found = True
                    break
            if not found:
                continue

            combined = "|".join(level_patterns)
            pattern = re.compile(combined, re.IGNORECASE)
            snippets = get_snippets(text, pattern)
        elif args.query:
            snippets = get_snippets(text, query_pattern)
        else:
            snippets = []

        match_count = len(snippets) if snippets else 1
        results.append((match_count, rel_path, snippets))

    results.sort(key=lambda x: -x[0])

    if not results:
        filters = []
        if args.query:
            filters.append(f"query='{args.query}'")
        if args.level is not None:
            filters.append(f"level={args.level}")
        if args.system:
            filters.append(f"system='{args.system}'")
        print(f"No adventures found matching {', '.join(filters)}.")
        return

    print(f"Found {len(results)} files:\n")
    for count, rel_path, snippets in results[:MAX_RESULTS]:
        print(f"  {rel_path}")
        for snippet in snippets:
            print(f"    > {snippet}")
        print()


def main():
    parser = argparse.ArgumentParser(
        description="RPG Collection Search Tool — indexes and searches PDFs, markdown, and JSON/YAML files."
    )
    parser.add_argument(
        "-d", "--directory",
        default=".",
        help="Root directory of your RPG collection (default: current directory)"
    )
    subparsers = parser.add_subparsers(dest="command")

    idx_parser = subparsers.add_parser("index", help="Build or update the search index")
    idx_parser.add_argument("--full", action="store_true", help="Force full re-index")

    search_parser = subparsers.add_parser("search", help="Full-text search across all files")
    search_parser.add_argument("query", help="Search query")
    search_parser.add_argument("--folder", help="Restrict to files under this folder")
    search_parser.add_argument("--filetype", help="Restrict to file extension (e.g., pdf, md)")

    monster_parser = subparsers.add_parser("monsters", help="Search for monsters/creatures")
    monster_parser.add_argument("query", help="Monster name or keyword")
    monster_parser.add_argument("--cr", help="Challenge rating or range (e.g., 0.25-2, 5, 10+)")
    monster_parser.add_argument("--type", help="Creature type (e.g., undead, beast)")
    monster_parser.add_argument("--source", help="Source book name filter")

    adv_parser = subparsers.add_parser("adventures", help="Search for adventures")
    adv_parser.add_argument("query", nargs="?", default=None, help="Search keyword")
    adv_parser.add_argument("--level", type=int, help="Character level (e.g., 0, 1, 5)")
    adv_parser.add_argument("--system", help="Game system (e.g., shadowdark, 5e)")

    args = parser.parse_args()

    if args.command:
        {
            "index": cmd_index,
            "search": cmd_search,
            "monsters": cmd_monsters,
            "adventures": cmd_adventures,
        }[args.command](args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
