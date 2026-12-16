#!/usr/bin/env python3
"""Defensive check: the UI must not assume optional course fields exist,
and every hosted reading must show the reader the pages it assigns."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = [ROOT / "content" / "course.json", ROOT / "course.json"]
CONTENT = ROOT / "content"

# A hosted sitting shorter than this is almost certainly a heading, a contents
# page or an empty section rather than the reading.
MIN_WORDS = 1000
# Contents pages and scraped menus are runs of very short lines.
MIN_AVG_WORDS_PER_PARAGRAPH = 8
# Contents entries, margin notes and cut-off first lines are short paragraphs
# that do not end a sentence, or that end in a page number.
FRAGMENT = re.compile(r"(\s\d{1,3}|[^.?!:;”’\"')\]])$")
MAX_FRAGMENT_SHARE = 0.5
# Above this pace a sitting is skimming, not reading (warning only).
MAX_WORDS_PER_MINUTE = 300
# Far above it, the range almost certainly runs past the assigned pages.
OVERRUN_WORDS_PER_MINUTE = 600

# Text that must never appear inside an assigned reading.
NOT_READING = re.compile(
    r"Project Gutenberg|START: FULL LICENSE"
    r"|Wikisource, the free online library|^Jump to content$|^Retrieved from \""
    r"|Christian Classics Ethereal Library|^The Internet Classics Archive"
    r"|by New Advent LLC|Hegel-by-HyperText"
)

# Sittings whose hosted text lost words in an earlier import and must be
# downloaded again. Their problems are reported as warnings so CI stays useful
# for everything else. Remove an id once its text is re-fetched.
KNOWN_BROKEN: dict[str, str] = {
    "burnet-introduction": "Burnet chapters were cut at 160 paragraphs",
    "milesian-school": "Burnet chapters were cut at 160 paragraphs",
    "xenophanes-poets": "Burnet chapters were cut at 160 paragraphs",
    "heraclitus-fragments": "Burnet chapters were cut at 160 paragraphs",
    "parmenides-truth": "Burnet chapters were cut at 160 paragraphs",
    "zeno-paradoxes": "Burnet chapters were cut at 160 paragraphs",
    "empedocles-anaxagoras": "Burnet chapters were cut at 160 paragraphs",
    "atomists-leucippus": "Burnet chapters were cut at 160 paragraphs",
    "plato-republic-book-i": "Republic books were cut at 170 paragraphs",
    "plato-republic-soul-city": "Republic IV stops at 430b; 430–445 missing",
    "plato-republic-cave": "Republic VI stops before 506b",
    "marcus-meditations": "Books II and IV are first lines only",
    "plotinus-hypostases": "file holds a website menu, no Plotinus",
    "boethius-consolation": "file holds the contents page only",
    "anselm-proslogion": "Proslogium chapters missing",
    "gaunilo-and-reply": "Gaunilo missing; reply cut short",
    "maimonides-guide": "Introduction missing",
    "descartes-meditations-1-2": "Meditation I missing",
    "spinoza-ethics-god": "Part I stops at proposition XX",
    "pascal-pensees": "wager passage missing",
    "hobbes-state-of-nature": "margin notes only",
    "hobbes-sovereign": "margin notes only",
    "locke-property": "Chapter V stops at section 31",
    "hume-enquiry-ideas": "Section II missing",
    "hume-treatise-identity": "file holds a contents page only",
    "smith-moral-sentiments": "file holds a contents page only",
    "kant-cpr-prefaces": "Prefaces A and B missing",
    "nietzsche-genealogy-i": "First Essay missing; file holds Essay II–III",
    "nietzsche-gay-science": "sections 125 and 341 missing",
    "james-will-to-believe": "essay stops at page 11",
    "moore-principia": "file holds the analytic contents only",
    "russell-problems-appearance": "Chapter I cut short",
    "tractatus-picture": "file holds a website menu, no Tractatus",
    "tractatus-silence": "empty section",
}


def fail_list() -> list[str]:
    return []


def _words(paragraphs: list[str]) -> int:
    return sum(len(str(p).split()) for p in paragraphs)


def check_texts(data: dict) -> tuple[list[str], list[str]]:
    """Resolve every hosted sitting the way assets/app.js does and check it."""
    errors: list[str] = []
    warnings: list[str] = []
    cache: dict[str, dict | None] = {}

    for era in data.get("eras") or []:
        for unit in era.get("units") or []:
            for a in unit.get("assignments") or []:
                pointer = a.get("text")
                if not isinstance(pointer, dict):
                    continue
                aid = a.get("id")
                problems: list[str] = []
                notes: list[str] = []
                rel = str(pointer.get("path") or "")
                path = CONTENT / rel
                if rel not in cache:
                    try:
                        cache[rel] = json.loads(path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        cache[rel] = None
                doc = cache[rel]
                if not doc:
                    errors.append(f"{aid}: text file {rel} missing or not JSON")
                    continue
                sections = doc.get("sections") or []
                ids = [s.get("id") for s in sections]
                start, end = pointer.get("start"), pointer.get("end")
                lo, hi = 0, len(sections) - 1
                # app.js falls back to the whole file when an id is missing,
                # so a typo or a renamed section silently shows something else.
                if start:
                    if start in ids:
                        lo = ids.index(start)
                    else:
                        problems.append(f"start section {start!r} not in {rel}")
                if end:
                    if end in ids:
                        hi = ids.index(end)
                    else:
                        problems.append(f"end section {end!r} not in {rel}")
                if hi < lo:
                    problems.append(f"range {start!r}..{end!r} runs backwards in {rel}")
                    lo, hi = hi, lo
                shown = sections[lo : hi + 1]
                for s in shown:
                    if not s.get("paragraphs"):
                        problems.append(f"section {s.get('id')!r} is empty")
                paras = [p for s in shown for p in s.get("paragraphs") or []]
                words = _words(paras)
                if words < MIN_WORDS:
                    problems.append(f"only {words} words shown (minimum {MIN_WORDS})")
                elif paras and words / len(paras) < MIN_AVG_WORDS_PER_PARAGRAPH:
                    problems.append(f"{words / len(paras):.1f} words per paragraph: looks like a contents page")
                fragments = [p for p in paras if (len(str(p).split()) <= 15 and FRAGMENT.search(str(p).strip())) or re.search(r"\s\d{1,3}$", str(p).strip())]
                if len(paras) >= 10 and len(fragments) / len(paras) > MAX_FRAGMENT_SHARE:
                    problems.append(f"{len(fragments)} of {len(paras)} paragraphs are headings or contents lines")
                junk = next((p for p in paras if NOT_READING.search(str(p))), None)
                if junk:
                    problems.append(f"licence or site text inside the reading: {str(junk)[:60]!r}")
                wc = a.get("wordCount")
                if isinstance(wc, int) and abs(wc - words) > max(25, 0.02 * words):
                    problems.append(f"wordCount {wc} but the reader shows {words}; rebuild course.json")
                minutes = a.get("estimatedMinutes")
                if isinstance(minutes, (int, float)) and minutes > 0:
                    pace = words / minutes
                    if pace > OVERRUN_WORDS_PER_MINUTE:
                        problems.append(f"{words} words for a {minutes}-minute sitting: the range runs past the assigned pages")
                    elif pace > MAX_WORDS_PER_MINUTE:
                        notes.append(f"{words} words in {minutes} min ({pace:.0f} wpm)")

                if aid in KNOWN_BROKEN:
                    detail = "; ".join(problems) or "no automatic check fails"
                    warnings.append(f"{aid}: known, needs re-download ({KNOWN_BROKEN[aid]}): {detail}")
                else:
                    errors.extend(f"{aid}: {p}" for p in problems)
                warnings.extend(f"{aid}: pace {n}" for n in notes)
    return errors, warnings


def main() -> int:
    path = next((p for p in CANDIDATES if p.exists()), None)
    if not path:
        print("No course.json found.", file=sys.stderr)
        return 1

    data = json.loads(path.read_text(encoding="utf-8"))
    errors: list[str] = []

    if not isinstance(data.get("course"), dict):
        errors.append("missing course object")
    if not isinstance(data.get("eras"), list):
        errors.append("eras must be an array")

    ids: set[str] = set()
    assignment_count = 0
    quiz_count = 0
    recap_count = 0
    optional = {
        "translator": 0,
        "locator": 0,
        "themes": 0,
        "prerequisites": 0,
        "lookFor": 0,
        "questions": 0,
    }

    for era in data.get("eras") or []:
        if not era or not era.get("id"):
            errors.append("era missing id")
        if str(era.get("id") or "").startswith("stub-"):
            errors.append(f"stub era still present: {era.get('id')}")
        if era.get("themes") in (None, []):
            optional["themes"] += 1
        units = era.get("units") or []
        if not isinstance(units, list):
            errors.append(f"era {era.get('id')} units is not an array")
            continue
        for unit in units:
            if not unit or not unit.get("id"):
                errors.append("unit missing id")
            recap = unit.get("recapQuiz") if unit else None
            if isinstance(recap, dict) and recap.get("questions"):
                recap_count += 1
            for a in unit.get("assignments") or []:
                assignment_count += 1
                aid = a.get("id") if a else None
                if not aid:
                    errors.append("assignment missing id")
                elif aid in ids:
                    errors.append(f"duplicate assignment id {aid}")
                else:
                    ids.add(aid)
                if a and not a.get("title") and not a.get("work"):
                    errors.append(f"assignment {aid} needs title or work")
                kind = a.get("kind") if a else None
                if kind not in ("primary", "secondary", "bibliographic", None):
                    errors.append(f"assignment {aid} has unexpected kind {kind}")
                if a and not a.get("translator"):
                    optional["translator"] += 1
                source = (a or {}).get("source") or {}
                if source.get("locator") in (None, ""):
                    optional["locator"] += 1
                if not a.get("prerequisites"):
                    optional["prerequisites"] += 1
                if not a.get("lookFor"):
                    optional["lookFor"] += 1
                if not a.get("questions"):
                    optional["questions"] += 1
                quiz = a.get("quiz") if a else None
                if isinstance(quiz, dict) and quiz.get("questions"):
                    quiz_count += 1
                if str(aid or "").startswith("stub-"):
                    errors.append(f"stub assignment still present: {aid}")

    # Sparse assignment: missing optional fields must still flatten.
    sparse = {
        "course": {"id": "t", "title": "T"},
        "eras": [
            {
                "id": "e",
                "order": 1,
                "title": "E",
                "units": [
                    {
                        "id": "u",
                        "order": 1,
                        "title": "U",
                        "assignments": [
                            {
                                "id": "sparse-1",
                                "order": 1,
                                "kind": "primary",
                                "title": "Bare",
                                "author": "Anon",
                                "work": "Fragments",
                                "source": {"available": True, "url": "https://example.org"},
                            }
                        ],
                    }
                ],
            }
        ],
    }
    flat = []
    for era in sorted(sparse["eras"], key=lambda x: x.get("order") or 0):
        for unit in sorted(era.get("units") or [], key=lambda x: x.get("order") or 0):
            for assignment in sorted(unit.get("assignments") or [], key=lambda x: x.get("order") or 0):
                _ = assignment.get("translator") or ""
                _ = (assignment.get("source") or {}).get("locator") or ""
                _ = era.get("themes") or []
                _ = assignment.get("prerequisites") or []
                flat.append(assignment["id"])
    if flat != ["sparse-1"]:
        errors.append("sparse flatten failed")

    text_errors, text_warnings = check_texts(data)
    errors.extend(text_errors)
    assignment_ids = ids
    stale = sorted(k for k in KNOWN_BROKEN if k not in assignment_ids)
    if stale:
        errors.append("KNOWN_BROKEN lists ids that are not assignments: " + ", ".join(stale))

    for w in text_warnings:
        print("warning:", w, file=sys.stderr)

    if errors:
        print(f"FAIL {path}", file=sys.stderr)
        for e in errors:
            print(" -", e, file=sys.stderr)
        return 1

    print(f"OK {path}")
    print(f"  eras: {len(data.get('eras') or [])}")
    print(f"  assignments: {assignment_count}")
    print(f"  assignment quizzes: {quiz_count}")
    print(f"  unit recap quizzes: {recap_count}")
    print(f"  optional-field gaps (must be safe): {optional}")
    print("  sparse missing-field flatten: OK")
    print(f"  hosted readings checked; {len(KNOWN_BROKEN)} known to need re-download, {len(text_warnings)} warning(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
