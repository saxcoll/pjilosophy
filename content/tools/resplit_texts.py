#!/usr/bin/env python3
"""One-off repair of hosted texts that were split on table-of-contents lines.

Why this exists
---------------
`ingest.py` sliced each Gutenberg book at the *first* match of each heading
pattern, which is usually the book's own table of contents. The last slice then
ran to the end of the file, Gutenberg licence included. `repair_texts.py` later
capped many sections at a fixed number of paragraphs, which threw away real
text wherever the slice had started in a contents page.

Most of the affected files still contain the whole reading, just filed under
the wrong section. This script rebuilds their sections from the paragraphs
already in `content/texts/*.json`: each section starts at the body heading (or
first sentence) and ends at the next section, an explicit end marker, or the
Gutenberg licence, whichever comes first. Site chrome, page markers and licence
text are dropped.

It only touches a file whose bytes match the hash recorded below, so running it
twice is a no-op. Texts whose words were actually lost need a fresh download;
those are not handled here.

Run from the repo root:
    python3 content/tools/resplit_texts.py
then rebuild the syllabus (word counts are recomputed):
    python3 content/tools/build_course.py
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXTS = ROOT / "content" / "texts"

# First paragraph of trailing Gutenberg / site matter. A section never runs past it.
LICENCE = re.compile(
    r"\*\*\* ?END OF (THE|THIS) PROJECT GUTENBERG"
    r"|^End of (the |this )?Project Gutenberg"
    r"|Updated editions will replace the previous one"
    r"|START: FULL LICENSE"
    r"|Project Gutenberg(-tm|™)",
    re.I,
)

# Paragraphs that are never reading text, wherever they sit.
JUNK = [
    re.compile(p)
    for p in (
        r"^\[Pg [0-9ivxlc]+\]$",
        r"^\{\d+\}$",
        r"^-{10,}$",
        r"^Copyright © \d{4} by New Advent",
        r"^MARIÆ IMMACULATÆ - SEDI SAPIENTIÆ$",
        r"^The Summa Theologiæ of St\. Thomas Aquinas Second and Revised Edition",
        r"^The Internet Classics Archive",
        r"^Browse and Comment$",
        r"^Buy Books and CD-ROMs$",
        r"^© 1994-2009$",
        r"^Download: A .*text-only version",
        r"^Commentary: .*comments have been posted",
        r"Translation of \"The Deeds of the Divine Augustus\"",
    )
]

# sha256 prefixes of the files this repair was written against.
EXPECTED = {
    "kant-groundwork": "0486805164ac4869",
    "lucretius-nature": "97c3183dccb31432",
    "locke-essay": "e62717df13e33d4c",
    "rousseau-contract-discourses": "f82ec38aa251ed08",
    "dubois-souls": "50788e7c5966cd59",
    "aristotle-physics": "2dd369cc7c1442a6",
    "aristotle-nicomachean-ethics": "8649c64405bbbbd0",
    "aristotle-metaphysics": "ed6993b30ce589ac",
    "aristotle-posterior-analytics": "0e24d08a43e3bfdc",
    "aristotle-categories": "04671bc1d0e559ba",
    "schopenhauer-will": "863cc592f156126b",
    "kierkegaard-selections": "9f3f860092f93368",
    "james-pragmatism": "69ac6e1822b19fde",
    "dewey-reconstruction": "00d44a5105c7f2db",
    "averroes-decisive": "191392303375eb26",
    "mill-utilitarianism": "8821f66651901310",
    "mill-on-liberty": "df60d33dc92abad4",
    "hume-dialogues": "7205ac7d4fa7591f",
    "descartes-discourse": "653836aa32f05562",
    "augustine-confessions": "741adcc964f7a240",
    "epictetus-enchiridion": "b49445d85b052026",
    "plato-euthyphro": "b27efceb6f7daef2",
    "plato-apology": "0a741cc809d6f118",
    "plato-crito": "9d99ac8f75315cb5",
    "plato-meno": "2a0f831d2856593b",
    "sextus-outlines": "65d1e171952305ca",
    "aquinas-summa": "a94996c3ed6919e3",
    "hegel-phenomenology": "2b838e34755956cc",
    "epicurus-menoeceus": "a2dee37c034863d2",
    "leibniz-monadology": "90c19b11939a7a96",
    "peirce-ideas-clear": "eb5ff42ae88f9881",
    "berkeley-principles": "d576b65716941ba6",
    "bacon-novum-organum": "4824142f5e66505e",
    "marx-manifesto": "9799d373a1e903d2",
    "maimonides-guide": "d6df3b21b87fbd44",
    "locke-second-treatise": "fd258536e1164fee",
    "kant-cpr": "ab87cd40ff41143f",
    "hume-enquiry": "86f343cf3ccc3b20",
    "russell-problems": "ec145714ba71ce1d",
    "nietzsche-genealogy": "cd5ff4fc407ca5e5",
}


@dataclass
class S:
    """One output section.

    start: regex for the paragraph that opens the section (searched after the
           previous section's start). nth picks a later occurrence, e.g. to
           step over a contents page.
    end:   optional regex for the first paragraph *not* in the section.
           Without it the section runs to the next section's start.
    """

    id: str
    locator: str
    heading: str
    start: str
    end: str | None = None
    nth: int = 1


INTRO_NOTE = "Translator’s introduction (Jowett), not part of the sitting"

SPECS: dict[str, dict] = {
    "kant-groundwork": {
        "sections": [
            S("preface", "Preface", "Preface", r"^PREFACE$"),
            S("sec-1", "First Section", "First Section: from common rational knowledge of morality to philosophical", r"^FIRST SECTION—"),
            S("sec-2", "Second Section", "Second Section: from popular moral philosophy to the metaphysic of morals", r"^SECOND SECTION—"),
            S("sec-3", "Third Section", "Third Section: from the metaphysic of morals to the critique of pure practical reason", r"^THIRD SECTION—"),
            S("concluding", "Concluding Remark", "Concluding Remark", r"^CONCLUDING REMARK$"),
        ],
    },
    "lucretius-nature": {
        "sections": [
            S("book-i", "Book I", "Book I", r"^Mother of Rome, delight of Gods and men", end=r"^BOOK II$"),
            S("book-iii", "Book III", "Book III", r"^BOOK III$", end=r"^BOOK IV$"),
        ],
    },
    "locke-essay": {
        "title": "An Essay Concerning Human Understanding (I.1–2; II.1, II.8)",
        "sections": [
            S("i-1", "Book I, Chapter I: Introduction", "Book I, Chapter I. Introduction", r"^BOOK I$"),
            S("i-2", "Book I, Chapter II: No innate speculative principles", "Book I, Chapter II. No Innate Speculative Principles", r"^CHAPTER II\.$", end=r"^CHAPTER III\.$"),
            S("ii-1", "Book II, Chapter I: Of ideas in general", "Book II, Chapter I. Of Ideas in General, and Their Original", r"^BOOK II$", end=r"^CHAPTER II\.$"),
            S("ii-8", "Book II, Chapter VIII: Primary and secondary qualities", "Book II, Chapter VIII. Some Further Considerations Concerning Our Simple Ideas", r"^CHAPTER VIII\.$", end=r"^CHAPTER IX\.$"),
        ],
    },
    "rousseau-contract-discourses": {
        "title": "The Social Contract (Books I–II) and Discourse on Inequality (Part I)",
        "sections": [
            # nth=2: the first BOOK I is Cole's chapter list.
            S("contract-i", "The Social Contract, Book I", "The Social Contract, Book I", r"^BOOK I$", nth=2),
            S("contract-ii", "The Social Contract, Book II", "The Social Contract, Book II", r"^BOOK II$", end=r"^BOOK III$"),
            # nth=2: the first FIRST PART belongs to the Discourse on the Arts and Sciences.
            S("inequality-1", "Discourse on the Origin of Inequality, Part I", "Discourse on the Origin of Inequality, Part I", r"^THE FIRST PART$", end=r"^THE SECOND PART$", nth=2),
        ],
    },
    "dubois-souls": {
        "sections": [
            S("ch-1", "Chapter I. Of Our Spiritual Strivings", "Of Our Spiritual Strivings", r"^Of Our Spiritual Strivings$", end=r"^II\.$"),
        ],
    },
    "aristotle-physics": {
        "sections": [
            S("phys-ii", "Physics II.1–3", "Book II, chapters 1–3", r"^Of things that exist, some exist by nature", end=r"^Part 4$"),
        ],
    },
    "aristotle-nicomachean-ethics": {
        "title": "Nicomachean Ethics (Books I, II, X)",
        "sections": [
            S("ne-i", "Book I", "Book I", r"^Every art and every inquiry", end=r"^-{10,}$"),
            S("ne-ii", "Book II", "Book II", r"^Virtue, then, being of two kinds", end=r"^-{10,}$"),
            S("ne-x", "Book X", "Book X", r"^After these matters we ought perhaps next to discuss pleasure", end=r"^-{10,}$"),
        ],
    },
    "aristotle-metaphysics": {
        "sections": [
            S("met-i", "Metaphysics I.1–2", "Book I, chapters 1–2", r'^"ALL men by nature desire to know', end=r"^Part 3\b"),
            S("met-iv", "Metaphysics IV.1–2", "Book IV, chapters 1–2", r'^"THERE is a science which investigates being as being', end=r"^Part 3\b"),
        ],
    },
    "aristotle-posterior-analytics": {
        "title": "Posterior Analytics I.1–3",
        "sections": [
            S("pa-i", "Posterior Analytics I.1–3", "Book I, chapters 1–3", r"^All instruction given or received by way of argument", end=r"^Since the object of pure scientific knowledge cannot be other"),
        ],
    },
    "aristotle-categories": {
        "sections": [
            S("cat-1", "Part 1", "Part 1", r"^Things are said to be named .equivocally."),
            S("cat-2", "Part 2", "Part 2", r"^Forms of speech are either simple"),
            S("cat-3", "Part 3", "Part 3", r"^When one thing is predicated of another"),
            S("cat-4", "Part 4", "Part 4", r"^Expressions which are in no way composite"),
            S("cat-5", "Part 5", "Part 5", r"^Substance, in the truest and primary", end=r"^Part 6$"),
        ],
    },
    "schopenhauer-will": {
        "title": "The World as Will and Idea (Book I §§1–3; Book II §§17–22)",
        "sections": [
            S("book-i", "First Book, §§1–3", "First Book. The World as Idea (§§1–3)", r"^First Book\. The World As Idea\.$", end=r"^§ 4\."),
            S("book-ii", "Second Book, §§17–22", "Second Book. The World as Will (§§17–22)", r"^Second Book\. The World As Will\.$", end=r"^§ 23\."),
        ],
    },
    "kierkegaard-selections": {
        "sections": [
            S("fear", "Fear and Trembling (Hollander’s selection)", "Fear and Trembling", r"^FEAR AND TREMBLING$", end=r"^PREPARATION FOR A CHRISTIAN LIFE$"),
        ],
    },
    "james-pragmatism": {
        "sections": [
            # nth=2: the first is the contents page.
            S("lec-1", "Lecture I. The Present Dilemma in Philosophy", "Lecture I. The Present Dilemma in Philosophy", r"^Lecture I\. — The Present Dilemma in Philosophy$", nth=2),
            S("lec-2", "Lecture II. What Pragmatism Means", "Lecture II. What Pragmatism Means", r"^Lecture II\. — What Pragmatism Means$", end=r"^Lecture III\. — "),
        ],
    },
    "dewey-reconstruction": {
        "sections": [
            S("ch-1", "Chapter I", "Chapter I. Changing Conceptions of Philosophy", r"^Man differs from the lower animals because he preserves"),
            S("ch-2", "Chapter II", "Chapter II. Some Historical Factors in Philosophical Reconstruction", r"^SOME HISTORICAL FACTORS IN PHILOSOPHICAL RECONSTRUCTION$", end=r"^CHAPTER III$"),
        ],
    },
    "averroes-decisive": {
        "sections": [
            # nth=2: the first is the title page.
            S("decisive", "Decisive Discourse", "A Decisive Discourse on the Delineation of the Relation between Religion and Philosophy", r"^A DECISIVE DISCOURSE ON THE DELINEATION", end=r"^Ia\.$", nth=2),
            S("appendix", "Appendix: on eternal knowledge", "Appendix: On the Problem of Eternal Knowledge", r"^Ia\.$", end=r"^(II|AN EXPOSITION OF THE METHODS.*)$"),
        ],
    },
    "mill-utilitarianism": {
        "title": "Utilitarianism (chs. I–II)",
        "sections": [
            S("ch-1", "Chapter I. General Remarks", "Chapter I. General Remarks", r"^CHAPTER I\.$"),
            S("ch-2", "Chapter II. What Utilitarianism Is", "Chapter II. What Utilitarianism Is", r"^CHAPTER II\.$", end=r"^CHAPTER III\.$"),
        ],
    },
    "mill-on-liberty": {
        "sections": [
            S("ch-1", "Chapter I. Introductory", "Chapter I. Introductory", r"^CHAPTER I\. INTRODUCTORY\.$"),
            S("ch-2", "Chapter II. Of the Liberty of Thought and Discussion", "Chapter II. Of the Liberty of Thought and Discussion", r"^CHAPTER II\. OF THE LIBERTY OF THOUGHT"),
            S("ch-3", "Chapter III. Of Individuality", "Chapter III. Of Individuality, as One of the Elements of Well-Being", r"^CHAPTER III\. OF INDIVIDUALITY", end=r"^(CHAPTER IV\b|What, then, is the rightful limit to the sovereignty)"),
        ],
    },
    "hume-dialogues": {
        "title": "Dialogues Concerning Natural Religion (Part I–II, X–XII)",
        "sections": [
            S("part-1", "Pamphilus to Hermippus; Part I", "Pamphilus to Hermippus; Part I", r"^PAMPHILUS TO HERMIPPUS$"),
            S("part-2", "Part II", "Part II", r"^I must own, CLEANTHES, said DEMEA, that nothing can more surprise me", end=r"^How the most absurd argument, replied CLEANTHES"),
            S("part-10", "Part X", "Part X", r"^It is my opinion, I own, replied DEMEA"),
            S("part-11", "Part XI", "Part XI", r"^I scruple not to allow, said CLEANTHES"),
            S("part-12", "Part XII", "Part XII", r"^After DEMEA.s departure, CLEANTHES and PHILO"),
        ],
    },
    "descartes-discourse": {
        "sections": [
            S("part-1", "Part I", "Prefatory Note; Part I", r"^PREFATORY NOTE BY THE AUTHOR$"),
            S("part-2", "Part II", "Part II", r"^I was then in Germany"),
            S("part-3", "Part III", "Part III", r"^PART III$"),
            S("part-4", "Part IV", "Part IV", r"^I am in doubt as to the propriety", end=r"^I would here willingly have proceeded"),
        ],
    },
    "augustine-confessions": {
        "sections": [
            S("book-vii", "Book VII", "Book VII", r"^BOOK VII$", end=r"^BOOK VIII$"),
            S("book-viii", "Book VIII", "Book VIII", r"^BOOK VIII$", end=r"^O Lord, I am Thy servant; I am Thy servant"),
            S("book-xi", "Book XI", "Book XI", r"^Lord, since eternity is Thine", end=r"^BOOK XII$"),
        ],
    },
    "epictetus-enchiridion": {
        "sections": [
            S("intro", "Editor’s introduction, not part of the sitting", "Introduction", r"^INTRODUCTION$"),
            S("part-1", "Enchiridion §§1–29", "The Enchiridion, §§1–29", r"^THE ENCHIRIDION$"),
            S("part-2", "Enchiridion §§30–53", "The Enchiridion, §§30–53", r"^XXX$", end=r"^The Library of Liberal Arts$"),
        ],
    },
    "plato-euthyphro": {
        "sections": [
            S("intro", INTRO_NOTE, "Introduction (Jowett)", r"^In the Meno, Anytus had parted from Socrates"),
            S("dialogue", "Euthyphro (Stephanus 2a–16a)", "Euthyphro", r"^PERSONS OF THE DIALOGUE"),
        ],
    },
    "plato-apology": {
        "sections": [
            S("intro", INTRO_NOTE, "Introduction (Jowett)", r"^In what relation the “Apology” of Plato"),
            S("dialogue", "Apology (Stephanus 17a–42a)", "Apology", r"^APOLOGY$"),
        ],
    },
    "plato-crito": {
        "sections": [
            S("intro", INTRO_NOTE, "Introduction (Jowett)", r"^The Crito seems intended"),
            S("dialogue", "Crito (Stephanus 43a–54e)", "Crito", r"^PERSONS OF THE DIALOGUE"),
        ],
    },
    "plato-meno": {
        "sections": [
            S("intro", INTRO_NOTE, "Introduction (Jowett)", r"^This Dialogue begins abruptly"),
            S("part-1", "Meno 70a–86c", "Meno, 70a–86c", r"^PERSONS OF THE DIALOGUE"),
            S("part-2", "Meno 86c–100b", "Meno, 86c–100b", r"^SOCRATES: Then, as we are agreed that a man should enquire"),
        ],
    },
    "sextus-outlines": {
        "sections": [
            S("essay", "Patrick’s essay on Sextus, not part of the sitting", "Sextus Empiricus and Greek Scepticism (Patrick’s essay)", r"^PYRRHONIC SKETCHES BY SEXTUS EMPIRICUS, TRANSLATED"),
            S("book-i", "Pyrrhonic Sketches, Book I", "Pyrrhonic Sketches, Book I", r"^PYRRHONIC SKETCHES$"),
        ],
    },
    "aquinas-summa": {
        "sections": [
            S("st-i-q1", "ST I q.1", "Sacred doctrine", r"^Article 1\. Whether, besides philosophy"),
            S("st-i-q2", "ST I q.2", "The existence of God (Five Ways)", r"^Article 1\. Whether the existence of God is self-evident"),
            S("st-i-ii-q90", "ST I–II q.90", "The essence of law", r"^Article 1\. Whether law is something pertaining to reason"),
            S("st-i-ii-q94", "ST I–II q.94", "The natural law", r"^Article 1\. Whether the natural law is a habit"),
        ],
    },
    "hegel-phenomenology": {
        "sections": [
            S("lordship", "B. Self-Consciousness: Lordship and Bondage (Φ178–196)", "Lordship and Bondage", r"^A: Independence and Dependence of Self-Consciousness", end=r"^The Unhappy Consciousness$"),
        ],
    },
    "epicurus-menoeceus": {
        "sections": [
            S("full", "Complete letter", "Letter to Menoeceus", r"^Greeting\.$", end=r"^Browse and Comment$"),
        ],
    },
    "leibniz-monadology": {
        "sections": [
            S("full", "Monadology §§1–90", "The Monadology", r"^1\. The Monad, of which we shall here speak", end=r"^This work is a translation and has a separate copyright"),
        ],
    },
    "peirce-ideas-clear": {
        "sections": [
            S("full", "Popular Science Monthly 12 (January 1878)", "How to Make Our Ideas Clear", r"^By C\. S\. PEIRCE", end=r"^Retrieved from"),
        ],
    },
    "berkeley-principles": {
        "sections": [
            # nth=2: the first PREFACE is in the contents list.
            S("intro-main", "Preface, Introduction and §§1–28", "Principles of Human Knowledge", r"^PREFACE$", nth=2),
        ],
    },
    "bacon-novum-organum": {
        "sections": [
            S("book-i", "Aphorisms, Book I", "Aphorisms—Book I", r"^APHORISMS—BOOK I$"),
        ],
    },
    "marx-manifesto": {
        "sections": [
            S("i", "Preamble; I. Bourgeois and Proletarians", "I. Bourgeois and Proletarians", r"^A spectre is haunting Europe"),
            S("ii", "II. Proletarians and Communists", "II. Proletarians and Communists", r"^PROLETARIANS AND COMMUNISTS$"),
        ],
    },
    "maimonides-guide": {
        "title": "The Guide for the Perplexed (I.50–52)",
        "sections": [
            S("i-50", "Part I, Chapter L", "Chapter L", r"^When reading my present treatise, bear in mind"),
            S("i-51", "Part I, Chapter LI", "Chapter LI", r"^There are many things whose existence is manifest"),
            S("i-52", "Part I, Chapter LII", "Chapter LII", r"^Every description of an object by an affirmative attribute", end=r"^CHAPTER LIII$"),
        ],
    },
    "locke-second-treatise": {
        "sections": [
            S("ch-2", "Chapter II. Of the State of Nature", "Chapter II. Of the State of Nature", r"^CHAPTER\. II\.$", end=r"^CHAPTER\. III\.$"),
            # Chapter VIII is not assigned; the old file carried it between V and XIX.
            S("ch-5", "Chapter V. Of Property", "Chapter V. Of Property", r"^CHAPTER\. V\.$", end=r"^CHAPTER\. (VI|VIII)\.$"),
            S("ch-19", "Chapter XIX. Of the Dissolution of Government", "Chapter XIX. Of the Dissolution of Government", r"^CHAPTER\. XIX\.$"),
        ],
    },
    "kant-cpr": {
        "title": "Critique of Pure Reason (Introduction)",
        "sections": [
            # nth=2: the first is in the contents page.
            S("intro", "Introduction", "Introduction", r"^Introduction$", end=r"^(I\. TRANSCENDENTAL DOCTRINE OF ELEMENTS|FIRST PART\. TRANSCENDENTAL ÆSTHETIC)\.$", nth=2),
        ],
    },
    "hume-enquiry": {
        "title": "An Enquiry Concerning Human Understanding (Sections IV, V, VII, VIII, X, XII)",
        "sections": [
            S("sec-4", "Section IV. Sceptical Doubts", "Section IV", r"^SECTION IV\.$"),
            S("sec-5", "Section V. Sceptical Solution", "Section V", r"^SECTION V\.$"),
            S("sec-7", "Section VII. Of the Idea of Necessary Connexion", "Section VII", r"^SECTION VII\.$"),
            S("sec-8", "Section VIII. Of Liberty and Necessity", "Section VIII", r"^SECTION VIII\.$"),
            S("sec-10", "Section X. Of Miracles", "Section X", r"^SECTION X$"),
            # The file's old "Section II" was the footnotes and the index.
            S("sec-12", "Section XII. Of the Academical or Sceptical Philosophy", "Section XII", r"^SECTION XII\.$", end=r"^Section II\.$"),
        ],
    },
    "nietzsche-genealogy": {
        # The old "essay-i" began at a cross-reference ("First Essay, paragraph
        # 14") in the middle of Essay II. The First Essay itself is not in the
        # file and has to be downloaded again.
        "title": "The Genealogy of Morals (Second Essay)",
        # The old cut fell mid-sentence; glue the two halves back together.
        "joins": [r"^First Essay, paragraph 14\), to sanctify revenge"],
        "sections": [
            S("essay-ii", "Second Essay", "Second Essay: “Guilt,” “Bad Conscience,” and the Like", r"^SECOND ESSAY\.$", end=r"^THIRD ESSAY\.$"),
        ],
    },
    "russell-problems": {
        "sections": [
            S("ch-1", "Chapter I. Appearance and Reality", "Chapter I. Appearance and Reality", r"^CHAPTER I\.$"),
            S("ch-5", "Chapter V. Knowledge by Acquaintance and Knowledge by Description", "Chapter V", r"^CHAPTER V\. KNOWLEDGE BY ACQUAINTANCE"),
            S("ch-6", "Chapter VI. On Induction", "Chapter VI", r"^CHAPTER VI\. ON INDUCTION"),
            S("ch-15", "Chapter XV. The Value of Philosophy", "Chapter XV", r"^CHAPTER XV\. THE VALUE OF PHILOSOPHY"),
        ],
    },
}


def flatten(doc: dict) -> list[str]:
    return [p for s in doc.get("sections") or [] for p in s.get("paragraphs") or []]


def find(paras: list[str], pattern: str, start: int, nth: int = 1) -> int | None:
    rx = re.compile(pattern)
    seen = 0
    for i in range(start, len(paras)):
        if rx.search(paras[i]):
            seen += 1
            if seen == nth:
                return i
    return None


def is_junk(p: str) -> bool:
    return any(rx.search(p) for rx in JUNK)


def resplit(tid: str, spec: dict, doc: dict) -> dict:
    paras = flatten(doc)
    licence = next((i for i, p in enumerate(paras) if LICENCE.search(p)), len(paras))
    starts: list[tuple[S, int, int | None]] = []
    cursor = 0
    for s in spec["sections"]:
        i = find(paras, s.start, cursor, s.nth)
        if i is None:
            raise SystemExit(f"{tid}: start of {s.id!r} not found ({s.start})")
        j = find(paras, s.end, i + 1) if s.end else None
        starts.append((s, i, j))
        cursor = i + 1

    sections = []
    for k, (s, i, j) in enumerate(starts):
        nxt = starts[k + 1][1] if k + 1 < len(starts) else len(paras)
        end = min(x for x in (j, nxt, licence if licence > i else None) if x is not None)
        body = []
        for p in paras[i:end]:
            if is_junk(p):
                continue
            if body and any(re.search(rx, p) for rx in spec.get("joins", [])):
                body[-1] = f"{body[-1]} {p}"
            else:
                body.append(p)
        words = sum(len(p.split()) for p in body)
        if words < 150:
            raise SystemExit(f"{tid}: section {s.id!r} has only {words} words")
        sections.append({"id": s.id, "locator": s.locator, "heading": s.heading, "paragraphs": body})

    out = dict(doc)
    if spec.get("title"):
        out["title"] = spec["title"]
    out["sections"] = sections
    return out


def main() -> int:
    changed = 0
    for tid, spec in SPECS.items():
        path = TEXTS / f"{tid}.json"
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()[:16]
        if digest != EXPECTED[tid]:
            print(f"  skip {tid}: not the file this repair was written for (already repaired?)")
            continue
        doc = json.loads(raw)
        new = resplit(tid, spec, doc)
        path.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary = ", ".join(f"{s['id']}={sum(len(p.split()) for p in s['paragraphs'])}w" for s in new["sections"])
        print(f"  {tid}: {summary}")
        changed += 1
    print(f"repaired {changed} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
