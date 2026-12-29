#!/usr/bin/env python3
"""Which words does recognition get wrong? Compares entries.raw_text (transcript) with entries.text (corrected).

Read-only. Needs the backend's Supabase settings, so run it inside the container:
  ssh <server> 'docker exec -i backend-diary-backend-1 python - --min-count 2' < scripts/diff-transcripts.py
"""
import argparse
import difflib
import os
import re
from collections import Counter

WORD = re.compile(r"[^\W_]+(?:['’ʼ-][^\W_]+)*")
MAX_WORDS = 4  # longer replacements are rephrasing, not a misheard term


def words(text):
    return WORD.findall(text or "")


def norm(word):
    return word.lower().replace("’", "'").replace("ʼ", "'")


def replacements(raw, fixed):
    """(heard, corrected) pairs; punctuation and letter case are ignored."""
    a, b = words(raw), words(fixed)
    ops = difflib.SequenceMatcher(a=list(map(norm, a)), b=list(map(norm, b)), autojunk=False).get_opcodes()
    for tag, i1, i2, j1, j2 in ops:
        if tag == "replace" and i2 - i1 <= MAX_WORDS and j2 - j1 <= MAX_WORDS:
            yield " ".join(map(norm, a[i1:i2])), " ".join(b[j1:j2])


def fetch():
    from supabase import create_client
    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    rows, page = [], 500
    while True:
        chunk = db.table("entries").select("raw_text,text").order("created_at").range(len(rows), len(rows) + page - 1).execute().data
        rows += chunk
        if len(chunk) < page:
            return rows


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--min-count", type=int, default=1, help="show pairs seen at least this many times")
    p.add_argument("--limit", type=int, default=40)
    args = p.parse_args()

    rows = [r for r in fetch() if r.get("raw_text") and r.get("text")]
    pairs, total, changed = Counter(), 0, 0
    for r in rows:
        found = list(replacements(r["raw_text"], r["text"]))
        pairs.update(found)
        changed += bool(found)
        total += len(words(r["raw_text"]))

    replaced = sum(n * len(heard.split()) for (heard, _), n in pairs.items())
    print(f"entries with a transcript: {len(rows)}, with replaced words: {changed}")
    print(f"words: {total}, replaced: {replaced} ({100 * replaced / max(total, 1):.1f}%)")
    print("\ncount  heard -> corrected")
    for (heard, fixed), n in [x for x in pairs.most_common() if x[1] >= args.min_count][: args.limit]:
        print(f"{n:5}  {heard} -> {fixed}")


if __name__ == "__main__":
    main()
