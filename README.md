# AI File Organizer

Tame a messy Downloads folder with a classification engine built on layered
heuristics — magic bytes, extensions, filename keywords and content scans —
wrapped in a safe plan → apply → undo workflow. Python standard library only.

## Quick start

```sh
cd 12-file-organizer

python organizer.py scan ~/Downloads
python organizer.py plan ~/Downloads --dest ~/Sorted           # dry run
python organizer.py apply ~/Downloads --dest ~/Sorted --by-date
python organizer.py undo organizer_manifest.json               # roll it all back
```

## How classification works

Signals are checked in order of reliability, and every file carries its
verdict's **reason and confidence**:

1. **Magic bytes** (0.98) — PNG/JPEG/GIF/PDF/MP3 signatures and MP4 `ftyp`
   boxes read from the file head. A JPEG saved as `.png` is still filed
   under `images`.
2. **Filename keywords** (0.80) — `Screenshot…`, `invoice…`, `IMG_…`.
3. **Extension** (0.90) — a broad map across images, documents, spreadsheets,
   presentations, audio, video, archives and code.
4. **Content scan** (0.55–0.70) — extensionless text files are sniffed for
   keywords like "invoice" or "meeting notes"; unclassifiable files land in
   `other/` rather than being guessed at.

## Safety model

- **`plan` never touches a file.** It prints every proposed move with its
  category, confidence and reason — review before you run anything.
- **`apply` journals a manifest.** Every move/copy is recorded; `undo`
  reverses the whole batch (in copy mode it deletes the copies, sources were
  never moved).
- **Collisions are suffixed, never overwritten.** `photo.jpg` arriving twice
  becomes `photo_1.jpg`.
- **Options:** `--by-date` files into `images/2026-05/…`, `--rename`
  `{date}_{name}{ext}` templates, `--recursive`, `--copy` instead of move.

## Tests

```sh
python -m unittest discover -s tests -v
```

11 tests: magic bytes beating a wrong extension, the full extension map,
filename/content keyword signals, plan purity (nothing on disk changes),
name-conflict suffixing against an already-populated destination, by-date
layout + rename templates, apply→undo round trips for both move and copy
modes, and scan reporting.

```
Ran 11 tests in 0.5s — OK
```

## Design notes

**Plan-then-apply.** File automation tools that act immediately are how photos
get lost. Separating *deciding* (pure, testable, printable) from *doing*
(journaled, reversible) makes the dangerous operation boring and auditable.

**Confidence is data, not vibes.** Every verdict reports which signal fired
and how much to trust it, so a human can eyeball the plan and spot the
0.55-confidence guesses before applying.

**Heuristics over ML.** A classifier model would be overkill (and a download)
for "which folder does this file belong in". Layered signals get the
overwhelming majority right, and the `other/` bucket keeps the tail honest.

## Screenshot

CLI tool — `scan` prints a category/confidence table; `plan` prints the full
move list with reasons before anything is touched.
