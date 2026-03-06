# rpgsearch

A CLI tool that indexes and searches collections of RPG (tabletop role-playing game) PDFs, markdown, JSON, and YAML files. Built to work well with [Claude Code](https://claude.ai/code) as a single-command search interface for large RPG libraries.

## Features

- **Full-text indexing** of PDFs (via `pdftotext`), markdown, JSON, and YAML files
- **Incremental re-indexing** — only processes new or changed files based on modification time and size
- **Compressed index** — uses gzip to keep the index file manageable (e.g., ~58MB for ~11,000 files)
- **Full-text search** with context snippets and match counts
- **Monster search** with CR range filtering — searches both structured JSON databases and full-text across all PDFs
- **Adventure search** by character level and game system
- **Zero dependencies** — standard library only, plus `pdftotext` for PDF extraction

## Requirements

- Python 3.8+
- `pdftotext` (from [poppler](https://poppler.freedesktop.org/))

### Install pdftotext

```bash
# macOS
brew install poppler

# Debian/Ubuntu
sudo apt-get install poppler-utils

# Fedora
sudo dnf install poppler-utils
```

## Usage

All commands accept `-d <directory>` to specify the root of your RPG collection. Defaults to the current directory.

### Build the index

```bash
# Index current directory
python3 rpgsearch.py index

# Index a specific directory
python3 rpgsearch.py -d ~/RPGs index

# Force full re-index (ignore cache)
python3 rpgsearch.py index --full
```

The index is saved as `_rpgsearch_index.json.gz` in the target directory.

### Full-text search

```bash
python3 rpgsearch.py search "vampire"
python3 rpgsearch.py search "hexcrawl" --folder Shadowdark
python3 rpgsearch.py search "magic sword" --filetype pdf
```

### Monster search

Searches structured `monsters.json` databases (auto-detected) plus full-text across all indexed files.

```bash
python3 rpgsearch.py monsters vampire --cr 0.25-2
python3 rpgsearch.py monsters "blood drain" --type undead
python3 rpgsearch.py monsters goblin --source "Flee Mortals"
python3 rpgsearch.py monsters dragon --cr 5+
```

### Adventure search

```bash
python3 rpgsearch.py adventures --level 0 --system shadowdark
python3 rpgsearch.py adventures "dungeon" --level 3
python3 rpgsearch.py adventures "fairy tale"
```

## How it works

1. **`index`** walks the directory tree and extracts text from all `.pdf`, `.md`, `.json`, and `.yaml` files. PDFs are processed with `pdftotext`. The extracted text is stored in a gzip-compressed JSON file keyed by relative path.

2. **`search`** loads the index and performs case-insensitive substring matching, returning files sorted by match count with context snippets around each match.

3. **`monsters`** first searches any `monsters.json` files found in the collection (structured search with exact CR, type, and source filtering), then performs a full-text search across all indexed files for broader coverage.

4. **`adventures`** searches for adventures matching level patterns (e.g., "level 0", "0-level", "3rd-level") and optionally filters by game system name.

## Monster database format

The structured monster search auto-discovers any `monsters.json` files in your collection. It expects entries with fields like:

```json
{
  "name": "Vampire Thrall",
  "challenge_rating": "1",
  "type": "Humanoid",
  "armor_class": 13,
  "hit_points": 40,
  "document__title": "Black Flag",
  "desc": "...",
  "actions_json": "...",
  "special_abilities_json": "..."
}
```

This is compatible with the [Open5e API](https://open5e.com/) format and similar databases.

## License

MIT
