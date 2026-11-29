#!/usr/bin/env python3
"""Shakespeare batch indexer — the demo's small version of the book's MapReduce.

Reads the Shakespeare text, splits it into words, sorts, and writes
index.json: word -> list of {play, act, scene, line, text}.

Input is a plain-text file prepared by setup.sh:
  * full text: Project Gutenberg Complete Works (pg100.txt), or
  * demo subset: 4 plays from shakespeare.mit.edu, each preceded by a
    "PLAY: <Title>" marker line, HTML stripped to plain text.

Play detection: a "PLAY: ..." marker sets the play; for the Gutenberg
single-file text, known play titles in ALL CAPS also set the play.
Act/scene are tracked from short lines matching ACT/SCENE + roman numerals.

Usage: python3 indexer.py --input data/shakespeare.txt --output data/index.json
Stdlib only. No network.
"""
import argparse
import json
import re
import sys
from collections import defaultdict

WORD_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")
ACT_RE = re.compile(r"^ACT\s+([IVXLCDM]+)\.?$", re.IGNORECASE)
SCENE_RE = re.compile(r"^SCENE\s+([IVXLCDM]+)\.?[.\s]*(.*)$", re.IGNORECASE)
PLAY_MARKER_RE = re.compile(r"^PLAY:\s*(.+?)\s*$")

# Play titles as they appear in the Gutenberg Complete Works (all caps).
PLAY_TITLES = [
    "THE TEMPEST", "THE TWO GENTLEMEN OF VERONA", "THE MERRY WIVES OF WINDSOR",
    "MEASURE FOR MEASURE", "THE COMEDY OF ERRORS", "MUCH ADO ABOUT NOTHING",
    "LOVE'S LABOUR'S LOST", "A MIDSUMMER NIGHT'S DREAM",
    "THE MERCHANT OF VENICE", "AS YOU LIKE IT", "THE TAMING OF THE SHREW",
    "ALL'S WELL THAT ENDS WELL", "TWELFTH NIGHT", "THE WINTER'S TALE",
    "KING JOHN", "THE LIFE AND DEATH OF KING RICHARD THE SECOND",
    "THE FIRST PART OF KING HENRY THE FOURTH",
    "THE SECOND PART OF KING HENRY THE FOURTH", "THE LIFE OF KING HENRY THE FIFTH",
    "THE FIRST PART OF KING HENRY THE SIXTH",
    "THE SECOND PART OF KING HENRY THE SIXTH",
    "THE THIRD PART OF KING HENRY THE SIXTH", "THE TRAGEDY OF KING RICHARD THE THIRD",
    "THE FAMOUS HISTORY OF THE LIFE OF KING HENRY THE EIGHTH",
    "THE HISTORY OF TROILUS AND CRESSIDA", "THE TRAGEDY OF CORIOLANUS",
    "TITUS ANDRONICUS", "THE TRAGEDY OF ROMEO AND JULIET",
    "THE LIFE OF TIMON OF ATHENS", "THE TRAGEDY OF JULIUS CAESAR",
    "THE TRAGEDY OF MACBETH", "THE TRAGEDY OF HAMLET, PRINCE OF DENMARK",
    "THE TRAGEDY OF HAMLET", "KING LEAR", "OTHELLO, THE MOOR OF VENICE",
    "OTHELLO", "ANTONY AND CLEOPATRA", "CYMBELINE",
    "THE TRAGEDY OF KING LEAR", "PERICLES, PRINCE OF TYRE",
    "THE WINTER'S TALE", "THE TWO NOBLE KINSMEN",
]

MAX_OCCURRENCES_PER_WORD = 50  # keep index.json a sane size


def normalise_title(raw):
    raw = raw.strip().strip(".").upper()
    for t in PLAY_TITLES:
        if raw == t or raw.startswith(t):
            return t.title()
    return raw.title()


def build_index(text_path):
    plays = []
    index = defaultdict(list)
    total_lines = 0
    total_words = 0
    play = "Unknown"
    act = ""
    scene = ""
    line_no = 0
    with open(text_path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            m = PLAY_MARKER_RE.match(line)
            if m:
                play = m.group(1).strip()
                if play not in plays:
                    plays.append(play)
                act, scene, line_no = "", "", 0
                continue
            upper = line.upper().rstrip(".")
            if upper in PLAY_TITLES:
                play = normalise_title(upper)
                if play not in plays:
                    plays.append(play)
                act, scene, line_no = "", "", 0
                continue
            if len(line) < 30:
                m = ACT_RE.match(line)
                if m:
                    act = m.group(1)
                    line_no = 0
                    continue
                m = SCENE_RE.match(line)
                if m:
                    scene = m.group(1)
                    line_no = 0
                    continue
            line_no += 1
            total_lines += 1
            words = WORD_RE.findall(line.lower())
            total_words += len(words)
            snippet = line[:90]
            for w in words:
                occ = index[w]
                if len(occ) < MAX_OCCURRENCES_PER_WORD:
                    occ.append([play, act, scene, line_no, snippet])
    if play != "Unknown" and play not in plays:
        plays.append(play)
    return {
        "words": {w: sorted(set(tuple(o) for o in occ))
                  for w, occ in index.items()},
        "meta": {
            "plays": sorted(set(plays)),
            "distinct_words": len(index),
            "total_lines": total_lines,
            "total_words": total_words,
        },
    }


def main():
    ap = argparse.ArgumentParser(description="Shakespeare batch indexer")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()
    data = build_index(args.input)
    # Convert occurrence tuples back to lists for JSON.
    out = {"meta": data["meta"],
           "words": {w: [list(o) for o in occ]
                     for w, occ in data["words"].items()}}
    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    print(f"indexed {data['meta']['total_words']} words, "
          f"{data['meta']['distinct_words']} distinct, "
          f"{data['meta']['total_lines']} lines, "
          f"plays: {', '.join(data['meta']['plays'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
