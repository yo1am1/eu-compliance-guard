"""Citation guard (2.0 bolt 018): check agent-written text against the retained official text.

Every "Article N" the text cites must exist in an act the latest run retained, and every
quotation must appear in an article word for word (ignoring case, whitespace and the style of
quotation marks). A quotation is checked against the article it is attributed to, so a real
sentence attributed to the wrong article is reported too. That is:

- the article cited before it in the same sentence ('Article 17 says "…"');
- the article cited in brackets right after it ('"…" (Article 17 GDPR)'), and when both are
  there the quotation must be in both;
- otherwise the one cited after it in the same sentence ('"…" is what Article 17 says'), unless
  that citation introduces the next quotation; when an article was cited earlier in the same
  paragraph the quotation must be in both, because '"…", unlike Article 17' reads the same way;
- otherwise the last article cited in an earlier sentence.

A citation that names its act, after it ("Article 17 GDPR", "Article 5(3) of the ePrivacy
Directive", "Article 99 of Regulation (EU) 2016/679") or directly before it ("GDPR Article 17",
"the AI Act (Article 5)"), is checked in that act only. Passing this check shows only that the
citations and quotations match the retained text; it says nothing about their meaning.
"""
from __future__ import annotations

from bisect import bisect_left
from typing import NamedTuple

from . import articles, jurisdictions as _jurisdictions

OPEN, CLOSE = "\"“„«", "\"”“»"  # “ closes a German „quotation“
MIN_QUOTE_WORDS = 3  # shorter quotations are usually defined terms, which are not checked
MAX_TEXT = 1_000_000


def _normal(text: str) -> str:
    table = {ord(c): "'" for c in "‘’‚‛"} | {ord(c): '"' for c in "“”„‟«»"}
    return " ".join(text.translate(table).split()).casefold()


# Common names of acts, per jurisdiction (jurisdictions.py). A citation next to one of these
# names, or to an EU act's number ("Regulation (EU) 2016/679"), is checked in that act.
KNOWN_ACTS = _jurisdictions.EU.known_acts
ACT_WINDOW = 120  # characters around a citation in which an act's name is looked for


def _tokens(text: str) -> list[str]:
    return "".join(char.lower() if char.isalnum() else " " for char in text).split()


def _spans(text: str) -> list[tuple[str, int, int]]:
    """Each word of letters and digits, as written, with its start and end."""
    spans, start = [], None
    for index, char in enumerate(text + " "):
        if char.isalnum():
            start = index if start is None else start
        elif start is not None:
            spans.append((text[start:index], start, index))
            start = None
    return spans


def act_names(targets) -> dict[str, list[list[str]]]:
    """Name token sequences per source target: its id, its EU act number and the act's common names."""
    names: dict[str, list[list[str]]] = {}
    declared = set()
    for target in targets:
        found = [_tokens(target.id)]
        version = _jurisdictions.version(target.intended_identifier, target.intended_url)
        if version and version["jurisdiction"] == "UK":
            found += [_tokens(name) for name in _jurisdictions.UK.known_acts.get(version["id"], ())]
            declared.add(version["id"])
        elif version:
            celex = version["celex"].split("-", 1)[0]
            base = "3" + celex[1:] if celex[0] == "0" else celex
            year, number = base[1:5], base[6:].lstrip("0") if len(base) > 6 else ""
            if number and base[5] in "RLD":
                found.append([year, number])
            found += [_tokens(name) for name in KNOWN_ACTS.get(base, ())]
            declared.add(base)
        names[target.id] = [item for item in found if item]
    # A well-known act the project did not declare is still recognised, so "Article 5 of the DSA" is
    # never checked against another act's Article 5.
    for base, known in KNOWN_ACTS.items():
        if base not in declared:
            names[f"{known[0]} (not declared)"] = [_tokens(name) for name in known] + [[base[1:5], base[6:].lstrip("0")]]
    for identity, known in _jurisdictions.UK.known_acts.items():
        if identity not in declared:
            names[f"{known[0]} (not declared)"] = [_tokens(name) for name in known]
    return names


INSTRUMENTS = {"Regulation", "Regulations", "Directive", "Decision", "Act", "Code", "Convention", "Treaty", "Order"}
UNRECOGNISED = "an act not recognised"


NUMBERING = {"eu", "ec", "eec", "euratom", "no"}  # in an act's number: "Regulation (EU) No 910/2014"
# Words that may stand between a provision and its act: "Article 5(1), first subparagraph, of the GDPR".
LINKING = {"of", "the", "in", "under", "eu", "regulation", "directive", "paragraph", "paragraphs", "point", "points",
           "first", "second", "third", "subparagraph"}
# Words that may stand between an act and its provision: "the GDPR, in Article 17", "the GDPR's Article 17".
LEADING_TO = {"in", "under", "at", "by", "its", "s", "see"}
# Before an act and a comma, these set it apart from the citation: "Unlike the GDPR, Article 105 applies".
CONTRAST = ({"unlike", "besides", "beyond", "than"}, {"contrast to", "addition to", "compared to", "compared with"})


class _Act(NamedTuple):
    """An act a citation names, and where its name starts in the text searched."""
    act: str
    start: int
    bound: bool  # tied to the citation by the wording itself, not only close to it


def _instrument(window: str) -> int | None:
    """Where 'Article 9 of the Product Liability Directive' or 'Article 4 of Directive (EU) 2019/770'
    names an instrument: "of" within its first words, then a capitalised Regulation, Directive, Act, ...
    'of this Regulation' is not one; 'of the same Regulation' is, because the act it points back to
    may be one the tool does not know."""
    words, position = [], 0
    for word in window.split()[:15]:
        position = window.index(word, position)
        words.append((word.strip(PUNCTUATION), position))
        position += len(word)
    of = next((index for index, (word, _) in enumerate(words[:5]) if index and word == "of"), None)
    if of is None:
        return None
    following = words[of + 1:of + 11]
    for index, (word, position) in enumerate(following):
        if word in INSTRUMENTS:
            return None if index and following[index - 1][0].lower() in ("this", "that") else position
    return None


def _act_after(window: str, names: dict[str, list[list[str]]]) -> _Act | None:
    """The act named after a citation: the first known name in the window, or an instrument no name matches."""
    spans = _spans(window)
    words = [word.lower() for word, _, _ in spans]
    best = None  # (first word, -length, act)
    for act, sequences in names.items():
        for sequence in sequences:
            for at in range(len(words) - len(sequence) + 1):
                if words[at:at + len(sequence)] == sequence:
                    best = min(best or (at, -len(sequence), act), (at, -len(sequence), act), key=lambda item: item[:2])
                    break
    instrument = _instrument(window)
    if instrument is not None:
        # "Regulation (EU) 2016/679" is one act; in "the Product Liability Directive, unlike the GDPR" the first counts.
        first = spans[best[0]][1] if best else len(window)
        between = [word.lower() for word, start, _ in spans if instrument < start < first]
        if best is None or first > instrument and not NUMBERING.issuperset(between):
            return _Act(UNRECOGNISED, instrument, True)
    if best is None:
        return None
    start, between = spans[best[0]][1], words[1:best[0]]
    linked = all(word in LINKING or word[0].isdigit() or len(word) == 1 or not word.strip("ivx")
                 or word in ("and", "or", "to") and between[index + 1:index + 2] and between[index + 1][0].isdigit()
                 for index, word in enumerate(between))
    apart = any(char in window[:start] for char in ",:|\n—")
    return _Act(best[2], start, linked and (not apart or "of" in between))


def _act_before(segment: str, names: dict[str, list[list[str]]]) -> _Act | None:
    """The act named directly before a citation, where `segment` ends; None when anything else stands between.

    `bound` tells "the AI Act Article 5", which belongs to this citation only, from "Article 17 GDPR, Article 5"."""
    spans = _spans(segment)
    while spans and spans[-1][0].lower() in LEADING_TO:
        spans.pop()
    if not spans:
        return None
    gap = segment[spans[-1][2]:]
    if "\n\n" in gap or not all(char.isalnum() or char.isspace() or char in LEADING + ",:)-–—’" for char in gap):
        return None
    bound = not any(char in ",:)-–—" for char in gap)
    words = [word.lower() for word, _, _ in spans]

    def contrasted(first: int) -> bool:
        lead = words[:first - 1] if first and words[first - 1] == "the" else words[:first]
        return "," in gap and (lead[-1:] and lead[-1] in CONTRAST[0] or " ".join(lead[-2:]) in CONTRAST[1])

    # "GDPR Regulation, Article 6" names the GDPR; "ePrivacy Regulation" is not the ePrivacy Directive.
    for extra in (0, 1) if spans[-1][0] == "Regulation" and words[-2:-1] == ["gdpr"] else (0,):
        ending = words[:len(words) - extra]
        known = max(((len(sequence) + extra, act) for act, sequences in names.items() for sequence in sequences
                     if ending[-len(sequence):] == sequence), key=lambda item: item[0], default=None)
        if known:
            break
    if known:
        if contrasted(len(words) - known[0]):
            return None
        start = spans[-known[0]][1]
        # "Regulation (EU) 2016/679 (GDPR), Article 5" names it; "(Article 1 GDPR) Article 5" closed another citation.
        return None if ")" in gap and segment[max(0, start - 1):start] != "(" else _Act(known[1], start, bound)
    # An act no name matches: "Directive (EU) 2019/770, Article 4", "the Product Liability Directive, Article 9".
    at = len(spans) - 1
    while at > 0 and (words[at].isdecimal() or words[at] in NUMBERING):
        at -= 1
    number = words[at + 1:]
    if spans[at][0] not in INSTRUMENTS or number and not any(word in NUMBERING or len(word) == 4 for word in number):
        return None
    if not number and (not at or spans[at - 1][0].islower() or words[at - 1] in ("the", "this", "that")):
        return None
    return None if contrasted(at) else _Act(UNRECOGNISED, spans[at][1], bound)


# Words that cite provisions: singular ones cite one, plural ones a list ("Sections 5 and 6").
CITING = {"article": ("Article", False), "art.": ("Article", False), "art": ("Article", False),
          "articles": ("Article", True), "arts.": ("Article", True), "arts": ("Article", True),
          "section": ("Section", False), "s.": ("Section", False), "sections": ("Section", True), "ss.": ("Section", True),
          "s": ("Section", False), "ss": ("Section", True), "reg": ("Regulation", False), "regs": ("Regulation", True),
          "regulation": ("Regulation", False), "reg.": ("Regulation", False), "regulations": ("Regulation", True),
          "regs.": ("Regulation", True)}
# Without a full stop these are also ordinary words ("10 s 20 times", "size S 38"), so they cite a
# provision only of a named act, or when a retained act has sections or regulations.
BARE = {"s", "ss", "reg", "regs"}
PUNCTUATION = "(),;:.'\"“”"
# Marks that may open a citing word in prose or Markdown: "(Article 5)", "**Art. 5**", "[Article 5]".
LEADING = "([{*_`'\"“‘«„"
# Hyphens, dashes and the minus sign may all join the ends of a range: "Articles 15–22".
DASHES = {code: "-" for code in (*range(0x2010, 0x2016), 0x2212)}


def _citations(text: str) -> list[tuple[int, str]]:
    """(position, key) for each 'Article N', 'Art. N', 'section 170', 's. 170', 'regulation 6',
    'reg. 6' or plural list ('Articles N and M') in the text."""
    found, words, position = [], [], 0
    for word in text.split():
        position = text.index(word, position)
        head, dot, rest = word.lstrip(LEADING).partition(".")
        if dot and rest[:1].isdecimal() and (head + dot).lower() in CITING:
            words += [(position, head + dot), (position, rest)]  # "Art.17" reads as "Art. 17"
        else:
            words.append((position, word))
        position += len(word)
    for index, (position, word) in enumerate(words):
        lowered = word.lstrip(LEADING).lower()
        if lowered not in CITING:
            continue
        name, plural = CITING[lowered]
        for at in range(index + 1, len(words)):
            following = words[at][1].translate(DASHES)
            # Both ends of a range count ("Articles 15–22"), and so do both articles of "Articles 13/14".
            parts = following.replace("/", "-").split("-") if name == "Article" else following.split("-")
            if name != "Article" and "/" in following:
                parts = [following]  # "Regulation 2016/679" is an act
            keys = [] if following[:1] == "(" else [
                key for part in parts if (key := articles.article_key(f"{name} {part.strip(PUNCTUATION)}"))]
            if not keys:
                if following.lower() in ("and", "or", "to", "&") or plural and (following[:1] == "(" or not following.strip("-")):
                    continue
                break
            found += [(position, key) for key in keys]
            if not following.endswith(",") and not plural:
                break
    return found


def _quotes(text: str) -> list[tuple[int, str]]:
    found, start = [], None
    for position, char in enumerate(text):
        if start is None and char in OPEN:
            start = position
        elif start is not None and char in CLOSE:
            quoted = text[start + 1:position]
            if len(quoted.split()) >= MIN_QUOTE_WORDS:
                found.append((start, quoted))
            start = None
        elif start is not None and char == "\n" and text[position + 1:position + 2] == "\n":
            start = None  # a quotation never spans paragraphs; an unmatched mark is ignored
    return found


def _breaks(text: str) -> list[int]:
    """Where sentences, list items and paragraphs end. "Art. 5 para. 1" does not end one: after a full stop
    the next word must start with a capital letter or an opening mark."""
    found = []
    for index, char in enumerate(text):
        if char == ";":
            found.append(index)
        elif char in ".!?":
            at = index + 1
            while text[at:at + 1] and text[at] in CLOSE + ")]’'*_":
                at += 1
            space = at
            while text[at:at + 1].isspace():
                at += 1
            if at == len(text) or at > space and (text[at].isupper() or text[at] in OPEN + "‘'*_`#|"):
                found.append(index)
        elif char == "\n":
            line = text[index + 1:index + 41].lstrip(" \t")
            if line[:1] in ("\n", "|", "#") or line[:2] in ("- ", "* ", "+ ", "> "):
                found.append(index)
    return found


class _Cited(NamedTuple):
    position: int
    keys: list[str]
    act: str | None
    start: int  # where the citation starts, its act's name included

    def holds(self, matches: list[str]) -> bool:
        """Whether a quotation found in `matches` ("source Article N") is in a provision cited here."""
        if self.act is not None:
            return any(f"{self.act} {key}" in matches for key in self.keys)
        return any(match.endswith(" " + key) for match in matches for key in self.keys)

    def __str__(self) -> str:
        return " or ".join(f"{self.act} {key}" if self.act else key for key in self.keys)


def _named(text: str, cited: list[tuple[int, str]], breaks: list[int], names) -> list[_Cited]:
    """The citations grouped by position, each group with the act it names, if any."""
    groups: dict[int, list[str]] = {}
    for position, key in cited:
        groups.setdefault(position, []).append(key)
    starts = list(groups)
    before = []
    for index, position in enumerate(starts):
        low = max(position - ACT_WINDOW, starts[index - 1] if index else 0)
        act = _act_before(text[low:position], names)
        before.append(act and act._replace(start=act.start + low))
    named = []
    for index, position in enumerate(starts):
        # The act is looked for up to the next citation, the end of the sentence or ACT_WINDOW characters.
        end = min(position + ACT_WINDOW, starts[index + 1] if index + 1 < len(starts) else len(text))
        word = position + len(text[position:end].split(None, 1)[0])
        at = bisect_left(breaks, word)
        end = min(end, breaks[at]) if at < len(breaks) else end
        after = _act_after(text[position:end], names)
        following = before[index + 1] if index + 1 < len(starts) else None
        if after and not after.bound and following and following.bound and following.start < end:
            # In "GDPR Article 5 and AI Act Article 99" the name after Article 5 belongs to Article 99.
            after = _act_after(text[position:following.start], names)
        own = before[index]
        act = after if after and (after.bound or own is None) else own
        named.append(_Cited(position, groups[position], act.act if act else None,
                            own.start if own and act is own else position))
    return named


# Words that may stand between the bracket and its citation: '"…" (see Article 17)'.
SEEING = {"see", "also", "cf", "eg", "e", "g", "ie", "i", "in", "the", "under"}


def _in_brackets(text: str, end: int, cited: _Cited) -> bool:
    """Whether the citation is in brackets right after the quotation that closes at `end`."""
    opened = cited.start  # a citation starts at its opening marks: "(Article 17"
    while text[opened] in LEADING:
        opened += 1
    between = text[end + 1:opened][:ACT_WINDOW].lstrip(" \t\n.,;*_")
    return between[:1] in ("(", "[") and len(between) < ACT_WINDOW and ")" not in between and "]" not in between and \
        SEEING.issuperset(_tokens(between))


def _attributions(text: str, quotes: list[tuple[int, str]], named: list[_Cited], breaks: list[int]) -> list[list[_Cited]]:
    """For each quotation, the citations whose provisions it must appear in (see the module's rule)."""
    def broken(start: int, end: int) -> bool:
        at = bisect_left(breaks, start)
        return at < len(breaks) and breaks[at] < end

    starts = [item.position for item in named]
    result, bracketed = [], set()  # bracketed: citations that already belong to the quotation before them
    for index, (start, quoted) in enumerate(quotes):
        end = start + len(quoted) + 1  # the closing mark
        following = bisect_left(starts, start)
        last = named[following - 1] if following else None
        next_cited = bisect_left(starts, end)  # a citation inside the quotation does not attribute it
        after = named[next_cited] if next_cited < len(named) else None
        next_quote = quotes[index + 1][0] if index + 1 < len(quotes) else len(text)
        own = last is not None and following - 1 not in bracketed and not broken(last.position, start)
        if after is not None and _in_brackets(text, end, after):
            bracketed.add(next_cited)
            # In 'Article 6 says "…" and "…" (Article 17)' the first quotation took Article 6.
            taken = index > 0 and last is not None and quotes[index - 1][0] > last.position
            result.append([last, after] if own and not taken else [after])
        elif own:
            result.append([last])
        elif after is not None and after.position < next_quote and not broken(end - 1, after.position) and not (
                next_quote < len(text) and not broken(after.position, next_quote)
                and (next_cited + 1 == len(named) or named[next_cited + 1].position > next_quote)):
            earlier = last if last is not None and following - 1 not in bracketed and "\n\n" not in text[last.position:start] else None
            result.append([earlier, after] if earlier else [after])
        else:
            result.append([last] if last else [])
    return result


def check(text: str, catalogue: dict[str, dict[str, dict]], names: dict[str, list[list[str]]] | None = None) -> dict:
    """Citations and quotations against the retained acts. With `names` (see act_names), a citation
    that names an act is checked in that act only."""
    whole = len(text) <= MAX_TEXT
    text = text[:MAX_TEXT]
    normal = {(source, key): _normal(item["title"] + " " + item["text"])
              for source, acts in catalogue.items() for key, item in acts.items()}
    breaks = _breaks(text)
    named = _named(text, _citations(text), breaks, names or {})
    if not any(key.startswith(("Section ", "Regulation ")) for acts in catalogue.values() for key in acts):
        named = [item for item in named
                 if item.act or text[item.position:item.position + 20].lstrip(LEADING).split()[0].lower() not in BARE]
    citations = []
    for key, act in dict.fromkeys((key, item.act) for item in named for key in item.keys):
        if act == UNRECOGNISED:
            citations.append({"article": key, "act": act, "found_in": [], "ok": False, "reason": "act-not-recognised"})
            continue
        if act is not None and act not in catalogue:
            citations.append({"article": key, "act": act, "found_in": [], "ok": False, "reason": "act-not-retained"})
            continue
        acts = [act] if act is not None and key in catalogue[act] else [] if act is not None else \
            sorted(source for source, items in catalogue.items() if key in items)
        citations.append({"article": key, "act": act, "found_in": acts, "ok": bool(acts)})
    quotations = []
    quotes = _quotes(text)
    for (_, quoted), attributed in zip(quotes, _attributions(text, quotes, named, breaks)):
        needle = _normal(quoted)
        matches = sorted(f"{source} {key}" for (source, key), body in normal.items() if needle in body)
        wrong = next((item for item in attributed if not item.holds(matches)), None)
        shown = " ".join(quoted.split())
        expected = wrong or (attributed[0] if attributed else None)
        quotations.append({"quote": shown if len(shown) <= 200 else shown[:197] + "...",
                           "attributed_to": str(expected) if expected else None,
                           "found_in": matches, "ok": bool(matches) and wrong is None})
    return {"acts": sorted(catalogue), "citations": citations, "quotations": quotations,
            "text_checked_whole": whole, "ok": whole and all(item["ok"] for item in citations + quotations)}


def format_check(report: dict) -> str:
    if not report["acts"]:
        return "No retained official text in the latest run: nothing can be checked. Run revalidate with sources first."
    lines = []
    for item in report["citations"]:
        cited = f"{item['article']} of {item['act']}" if item.get("act") else item["article"]
        if item["ok"]:
            lines.append(f"- {cited}: exists in {', '.join(item['found_in'])}")
        elif item.get("reason") == "act-not-recognised":
            lines.append(f"- {item['article']}: NOT CHECKED, it cites an act the tool does not recognise; "
                         "declare that act as a source target to check it")
        elif item.get("reason") == "act-not-retained":
            lines.append(f"- {cited}: NOT CHECKED, the latest run retained no text of {item['act']}")
        else:
            lines.append(f"- {cited}: NOT FOUND in " + (item["act"] if item.get("act") else "any retained act"))
    for item in report["quotations"]:
        if item["ok"]:
            lines.append(f"- quotation \"{item['quote']}\": verbatim in {', '.join(item['found_in'])}")
        elif item["found_in"]:
            lines.append(f"- quotation \"{item['quote']}\": attributed to {item['attributed_to']}, "
                         f"but it is in {', '.join(item['found_in'])}")
        else:
            lines.append(f"- quotation \"{item['quote']}\": NOT FOUND verbatim in any retained article")
    if not lines:
        lines.append("No article citation or quotation found in the text.")
    if not report["text_checked_whole"]:
        lines.append(f"NOT CHECKED: the text after its first {MAX_TEXT:,} characters. Split it and check each part.")
    lines.append(f"{'All' if report['ok'] else 'Not all'} citations and quotations match the retained text of "
                 f"{', '.join(report['acts'])}. This checks wording only, not legal meaning.")
    return "\n".join(lines)
