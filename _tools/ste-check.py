#!/usr/bin/env python3
"""Flag what is measurable against the Simplified Technical English rules.

    python3 -I _tools/ste-check.py FILE [--procedure] [--strict]

Warns about long sentences (25 words; 20 with --procedure), long paragraphs (more than 6
sentences), semicolons, probable passive voice and a short list of padded words, in English and
Spanish. It does not judge meaning: the rules are in memoria/escritura/ste.md. Exit 1 only with
--strict and at least one warning.
"""
import re
import sys
from pathlib import Path

PADDED = {
    "en": {"utilize": "use", "utilise": "use", "commence": "start", "in order to": "to", "prior to": "before",
           "terminate": "stop", "ascertain": "find out", "subsequently": "then", "approximately": "about"},
    "es": {"utilizar": "usar", "efectuar": "hacer", "proceder a": "(quitar)", "con el fin de": "para", "a fin de": "para",
           "con anterioridad a": "antes de", "en el caso de que": "si", "realizar": "hacer"},
}
PASSIVE = {
    "en": re.compile(r"\b(?:is|are|was|were|be|been|being)\s+\w+(?:ed|en)\b", re.I),
    "es": re.compile(r"\b(?:es|son|fue|fueron|será|serán|ser|sido)\s+\w+(?:ado|ada|ados|adas|ido|ida|idos|idas)\b", re.I),
}
STOP_ES = {"el", "la", "los", "las", "de", "que", "y", "en", "un", "una", "por", "con", "para", "se", "del", "al"}
STOP_EN = {"the", "of", "and", "to", "in", "is", "that", "for", "with", "on", "a", "an", "be", "are"}


def language(text):
    words = re.findall(r"[a-záéíóúñü]+", text.lower())
    es = sum(w in STOP_ES for w in words)
    en = sum(w in STOP_EN for w in words)
    return "es" if es > en else "en"


def prose_blocks(text):
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    for block in re.split(r"\n\s*\n", text):
        lines = [l for l in block.splitlines() if l.strip() and not l.lstrip().startswith(("#", "|", ">", "---"))]
        if lines:
            yield " ".join(l.strip().lstrip("-*0123456789. ") for l in lines)


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    text = Path(args[0]).read_text()
    lang = language(text)
    limit = 20 if "--procedure" in args else 25
    warnings = []
    for block in prose_blocks(text):
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", block) if s.strip()]
        if len(sentences) > 6:
            warnings.append(f"paragraph with {len(sentences)} sentences: '{block[:50]}…'")
        for s in sentences:
            n = len(s.split())
            if n > limit:
                warnings.append(f"{n} words (limit {limit}): '{s[:60]}…'")
            if ";" in s:
                warnings.append(f"semicolon: '{s[:60]}…'")
            if PASSIVE[lang].search(s):
                warnings.append(f"probable passive: '{s[:60]}…'")
            for word, better in PADDED[lang].items():
                if re.search(rf"\b{re.escape(word)}\b", s, re.I):
                    warnings.append(f"padded '{word}' -> {better}")
    print(f"language: {lang}")
    for w in warnings:
        print("warn:", w)
    print(f"{len(warnings)} warning(s)")
    return 1 if warnings and "--strict" in args else 0


if __name__ == "__main__":
    sys.exit(main())
