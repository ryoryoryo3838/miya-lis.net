#!/usr/bin/env python3
# SPDX-License-Identifier: CC0-1.0
"""Admit the vault's subject hierarchy (SKOS, Turtle) to the site.

    subjects.py SOURCE PROJECTION TARGET

SOURCE is generated in the private vault, outside the public projection, so it
is held to the projection here: every page it names must be a projected tree
under its projected title, and every subject must stand in the projected
subjects note. Only the forms the vault's generator writes are read; anything
else, a comment included, counts as a mismatch.

A file that does not match is left out and the site is built without it: this
happens when a page changed and the vault has not regenerated the file yet, and
regenerating it triggers another build. The log is public, so it never says
which name did not match.
"""
import json
import pathlib
import re
import sys
from urllib.parse import unquote

SITE = "https://miya-lis.net/"
SCHEME = SITE + "subjects/"
CREDIT = {
    "# Class marks (skos:closeMatch) and the top levels are from the Integrative Levels",
    "# Classification (ILC), 2nd edition, 2019, by Claudio Gnoli and ISKO Italia:",
    "# http://www.iskoi.org/ilc/ , licensed under CC BY 3.0,",
    "# http://creativecommons.org/licenses/by/3.0/ . Changes: a selection of classes,",
    "# with Japanese labels, and further subjects added.",
}
PREFIXES = {
    "@prefix skos: <http://www.w3.org/2004/02/skos/core#> .",
    "@prefix dcterms: <http://purl.org/dc/terms/> .",
}
IRI = r"<([^<>\s]*)>"
TEXT = r'("(?:[^"\\]|\\.)*")@ja'
FACT = re.compile(
    r"(?:a skos:(?:ConceptScheme|Concept)"
    r"|(?:dcterms:title|skos:prefLabel) " + TEXT +
    r"|(?:skos:(?:inScheme|topConceptOf|broader|closeMatch)|dcterms:(?:source|subject)) "
    + IRI + r"(?:, " + IRI + r")*) [;.]")
SUBJECT_LINE = re.compile(r"^ *- (.+?)(?: `[A-Za-z0-9]+`)?\s*$", re.M)


def admissible(turtle, projection):
    titles = {tree["id"]: tree["title"] for tree in projection["trees"]}
    note = next((tree for tree in projection["trees"] if tree["id"] == "subjects"), None)
    if note is None:
        return False
    subjects = {name for part in note["content"] if part["kind"] == "markdown"
                for name in SUBJECT_LINE.findall(part["text"])}

    def known(iri):
        if iri.startswith(SCHEME + "#"):
            return unquote(iri[len(SCHEME) + 1:]) in subjects
        if iri.startswith(SITE):
            return iri[len(SITE):].rstrip("/") in titles
        return re.fullmatch(r"http://www\.iskoi\.org/ilc/2/(?:scheme|class/[A-Za-z0-9]+)", iri) is not None

    # The licence of the classes asks for this credit.
    if not CREDIT <= set(turtle.splitlines()):
        return False

    label = None  # what the block being read may be called
    for line in turtle.splitlines():
        if not line.strip() or line in CREDIT or line in PREFIXES:
            continue
        head = re.match(IRI + " ", line)
        if head:
            iri = head[1]
            if not iri.startswith(SITE) or not known(iri):
                return False
            label = unquote(iri[len(SCHEME) + 1:]) if iri.startswith(SCHEME + "#") else titles[iri[len(SITE):].rstrip("/")]
            fact = line[head.end():]
        else:
            fact = line.strip()
        form = FACT.fullmatch(fact)
        if not form or label is None:
            return False
        if form[1] and json.loads(form[1]) != label:
            return False
        if not all(known(iri) for iri in re.findall(IRI, fact if not form[1] else "")):
            return False
    return label is not None


def main():
    source, projection, target = map(pathlib.Path, sys.argv[1:4])
    target.unlink(missing_ok=True)
    if not source.is_file():
        print("::warning::subjects.ttl: not in the vault; the site is built without it")
        return
    turtle = source.read_text(encoding="utf-8")
    if not admissible(turtle, json.loads(projection.read_text(encoding="utf-8"))):
        print("::warning::subjects.ttl: does not match the public projection; the site is built without it")
        return
    target.write_text(turtle, encoding="utf-8")
    print("subjects.ttl: matches the public projection")


if __name__ == "__main__":
    main()
