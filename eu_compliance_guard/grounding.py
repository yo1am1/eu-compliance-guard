"""Ground declared facts in project files with a local, explainable index.

No embeddings, model or network: Okapi BM25 over identifier-split tokens of the text files under
the declarations' files root, with a curated lexicon of legal concepts that expands each query.
Every candidate is a file:line with the file's digest. Grounding finds where code shows a
technical fact; it never decides what the law requires, and organisational facts (lawful basis,
establishment, roles, size, sector) are never observable from code.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import heapq
import math
import os
from pathlib import Path
import stat
import unicodedata

from . import files, models as m, revalidation as r
from .errors import CodedError

MAX_FILES = 2000
MAX_FILE_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
# Dependency and build folders. Hidden (dot) folders are never read either: .git, .venv, this tool's own.
SKIP_DIRS = {"node_modules", "venv", "env", "__pycache__", "dist", "build", "target", "vendor", "coverage"}
TEXT_SUFFIXES = (".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rb", ".java", ".kt", ".php", ".cs", ".rs",
                 ".swift", ".scala", ".dart", ".ex", ".exs", ".kts", ".mts", ".cts", ".astro", ".prisma", ".erb", ".ejs",
                 ".hbs", ".twig", ".j2", ".jinja", ".html", ".htm", ".vue", ".svelte", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
                 ".md", ".txt", ".sql", ".tf", ".sh", ".graphql", ".proto", ".xml", ".properties", ".env.example")
TEXT_NAMES = {"Dockerfile", "Procfile", "Makefile"}
# Written by a tool, not by the project: a minified library or a lockfile holds every word of the
# lexicon on a few long lines and says nothing about what the project itself does.
GENERATED = (".min.js", ".min.mjs", ".min.css", "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml")
TEST_DIRS = {"tests", "test", "testing", "benches", "__tests__", "cypress"}
TEST_NAMES = {"conftest.py", "tests.py", "tests.rs"}


def _project_folder(name: str) -> bool:
    return name not in SKIP_DIRS and not name.startswith(".")


def _project_text(name: str) -> bool:
    lower = name.lower()
    return (name in TEXT_NAMES or lower.endswith(TEXT_SUFFIXES)) and not lower.endswith(GENERATED)


def is_project_file(path: str) -> bool:
    """Whether ground, graph and pr-check read this path: a text file the project wrote, outside
    dependency, build and hidden (dot) folders."""
    *folders, name = path.split("/")
    return all(map(_project_folder, folders)) and _project_text(name)


def is_test_file(path: str) -> bool:
    """Test code by its folder (tests, __tests__, benches …) or its name (test_*.py, *_test.go,
    *.spec.ts, tests.py …). Its data is fixtures, not processing. Names production code also uses are
    not enough: job_spec.py, or encrypt.py in a folder e2e (end-to-end encryption) that is not at the top."""
    *folders, name = path.split("/")
    stem, _, suffix = name.rpartition(".")
    return (any(part in TEST_DIRS for part in folders) or folders[:1] == ["e2e"] or name in TEST_NAMES
            or name.startswith("test_") or ".test." in name or ".spec." in name or stem.endswith("_test")
            or suffix != "py" and stem.endswith("_spec"))


def reading_rank(path: str) -> int:
    """What a reader should see first: the project's code, then its prose and data files, then its tests."""
    return 2 if is_test_file(path) else 1 if path.endswith((".md", ".txt", ".json")) else 0

# Concept -> terms that suggest it in code. Observable concepts describe technical behaviour.
CONCEPTS = {
    "personal_data": ("Personal data fields", {"email", "phone", "address", "name", "surname", "birth", "birthday",
                      "dob", "gender", "ip", "location", "geolocation", "user", "profile", "account", "customer"}),
    "special_category": ("Health or other special-category data", {"health", "weight", "height", "bmi", "medical",
                         "diagnosis", "biometric", "heart", "pregnancy", "religion", "ethnicity", "sexual", "disability"}),
    "children": ("Age and children", {"age", "birth", "dob", "minor", "child", "children", "parental", "kid", "teen"}),
    "tracking": ("Cookies and tracking", {"cookie", "cookies", "localstorage", "sessionstorage", "analytics", "tracking",
                 "tracker", "pixel", "gtag", "ga", "segment", "mixpanel", "amplitude", "hotjar", "fingerprint", "posthog", "matomo", "sendbeacon"}),
    "consent": ("Consent capture", {"consent", "opt", "optin", "checkbox", "banner", "cmp", "agree", "accept"}),
    "marketing": ("Marketing communications", {"newsletter", "marketing", "campaign", "unsubscribe", "mailchimp",
                  "sendgrid", "promo", "promotion"}),
    "ai": ("AI and model calls", {"llm", "openai", "anthropic", "gpt", "claude", "completion", "complete", "prompt",
           "embedding", "model", "chatbot", "inference"}),
    "third_party": ("Third parties and transfers", {"api", "requests", "fetch", "axios", "webhook", "stripe", "twilio",
                    "reqwest", "ureq", "httpx", "aiohttp", "urlopen", "boto3",
                    "s3", "bucket", "upload", "vendor", "processor", "endpoint"}),
    "retention": ("Retention and deletion", {"delete", "deletion", "purge", "ttl", "expire", "expiry", "retention",
                  "retain", "days", "max", "remove"}),
    "subscription": ("Subscriptions and pricing", {"subscription", "subscribe", "renew", "auto", "cancel",
                     "cancellation", "refund", "trial", "price", "billing", "plan", "checkout", "withdrawal"}),
    "security": ("Security of processing", {"password", "hash", "bcrypt", "argon", "encrypt", "encryption", "token",
                 "secret", "tls", "auth", "session", "mfa"}),
    "accessibility": ("Accessibility", {"aria", "alt", "tabindex", "role", "label", "contrast", "a11y"}),
}
# Terms specific enough to flag a line on their own; other concept terms need a second one.
STRONG = {"health", "medical", "diagnosis", "biometric", "pregnancy", "religion", "ethnicity", "sexual", "disability",
          "bmi", "minor", "parental", "child", "children", "consent", "cookie", "cookies", "llm", "openai", "anthropic",
          "gpt", "newsletter", "unsubscribe", "subscription", "cancellation", "refund", "withdrawal", "retention",
          "geolocation", "fingerprint", "analytics", "tracking", "gtag", "mixpanel", "hotjar", "aria", "dob",
          "phone", "surname", "birthday", "localstorage", "sessionstorage", "posthog", "matomo", "sendbeacon",
          "mailchimp", "sendgrid", "stripe", "twilio", "a11y",
          # HTTP clients with an unambiguous name, unlike Python's "requests" (see `graph.HTTP_MODULES`).
          "reqwest", "ureq", "axios", "httpx", "aiohttp", "urlopen", "boto3"}
# Words that are health data only about a person: alone they are layout ("font-weight", "height").
NEEDS_PERSON = {"weight", "height", "heart"}
# Words that say a line is about a person or a record of one.
PERSON = {"user", "users", "customer", "customers", "patient", "patients", "person", "member", "members", "account",
          "accounts", "profile", "consent", "personal", "data", "record", "records", "form"}
# Children of a tree or a process far outnumber young people in code, so these words count only
# beside one that is about a person.
YOUNG = {"child", "children"}
YOUNG_PERSON = PERSON - {"data", "record", "records"} | {
    "age", "birth", "birthday", "dob", "parental", "parents", "guardian", "teen", "minor", "kid", "underage", "name", "email",
    "phone", "privacy", "safety", "under", "years", "registration", "signup", "school", "adult", "adults"}
# A term beside one of these words, on a line about no person, means something else: a health check,
# a parcel's tracking number, a version number's "minor", the "kid" that names a signing key.
MEANS_ELSE = {"health": {"check", "checks", "healthcheck", "probe", "probes", "liveness", "readiness"},
              "tracking": {"number", "numbers", "issue", "issues", "shipment", "parcel"},
              "minor": {"major", "patch", "version", "versions", "semver", "release", "revision"},
              "kid": {"jwt", "jwk", "jwks", "key", "keys", "token", "header", "headers", "span"}}
# Names that splitting would take apart: `localStorage` is also kept whole, as "localstorage".
WHOLE_NAMES = {"localstorage", "sessionstorage", "sendbeacon", "openai", "a11y", "boto3", "s3"}
CONCEPT_TERMS = frozenset(term for _, terms in CONCEPTS.values() for term in terms)
# Organisational facts are owner decisions or legal positions; code can never show them.
# Words naming organisational or legal judgements that code cannot show (whole words, any case).
NOT_OBSERVABLE_WORDS = frozenset({
    "lawful", "legal", "legitimate", "establishment", "establishments", "controller", "controllers",
    "processor", "processors", "role", "roles", "enterprise", "size", "sizes", "sector", "sectors",
    "dpia", "contract", "contracts", "policy", "policies", "notice", "notices"})


def _key_words(text: str) -> set[str]:
    return set("".join(char.lower() if char.isalnum() else " " for char in text).split())


def not_observable(scope: m.Scope) -> frozenset[str]:
    """Ids of facts only a person can confirm: every lawful basis and size or sector fact, and any
    fact whose key names an organisational or legal judgement."""
    ids = {fact.id for fact in scope.size_and_sector}
    ids.update(activity.lawful_basis.id for activity in scope.activities)
    ids.update(fact.id for fact in m.scope_facts(scope) if _key_words(fact.key) & NOT_OBSERVABLE_WORDS)
    return frozenset(ids)


STOPWORDS = {"the", "and", "for", "with", "this", "that", "from", "are", "is", "of", "to", "in", "on", "by", "as", "or",
             "be", "if", "it", "at", "an", "a", "def", "return", "self", "none", "true", "false", "const", "let", "var",
             "function", "import", "public", "private", "class", "new", "not", "known", "unknown", "assumed"}


def tokens(text: str) -> list[str]:
    """Identifier-aware tokens: snake_case, camelCase and digits split; lower-cased."""
    return [word.lower() for word in _words(text) if len(word) > 1 and word.lower() not in STOPWORDS]


def _lower(char: str) -> bool:
    return "a" <= char <= "z"


class _Runs(dict):
    """A str.translate table that keeps ASCII letters and decimal digits and turns the rest into spaces."""

    def __missing__(self, code: int):
        char = chr(code)
        self[code] = kept = code if (char.isascii() and char.isalpha()) or char.isdecimal() else " "
        return kept


_RUNS = _Runs()


def _words(text: str) -> list[str]:
    """`_split`, faster: most runs of letters or digits are one word ("return", "Path", "HTTP", "42"),
    which str methods tell without a character loop; only mixed runs are split by hand, and those in
    WHOLE_NAMES are kept beside their parts."""
    words = []
    for run in text.translate(_RUNS).split():
        if run.isdecimal() or (run.isalpha() and (run.isupper() or run[1:].islower())):
            words.append(run)
        else:
            words += _split(run)
            if run.lower() in WHOLE_NAMES:
                words.append(run)
    return words


def _split(text: str) -> list[str]:
    """Split identifiers without a regular expression: 'setCookie_maxAge2' -> set, Cookie, max, Age, 2.

    A letter followed by lower-case letters is a word; an upper-case run is a word up to the
    letter that starts the next capitalised word; a digit run is a word; anything else separates.
    """
    words, index, size = [], 0, len(text)
    while index < size:
        char = text[index]
        if char.isascii() and char.isalpha():
            end = index + 1
            if end < size and _lower(text[end]):
                while end < size and _lower(text[end]):
                    end += 1
            elif not _lower(char):
                while end < size and "A" <= text[end] <= "Z":
                    end += 1
                if end < size and _lower(text[end]) and end - index > 1:
                    end -= 1
            words.append(text[index:end])
            index = end
        elif char.isdecimal():
            end = index + 1
            while end < size and text[end].isdecimal():
                end += 1
            words.append(text[index:end])
            index = end
        else:
            index += 1
    return words


@dataclass
class Line:
    path: str
    number: int
    text: str
    terms: Counter


@dataclass
class Index:
    root: Path
    lines: list[Line] = field(default_factory=list)
    digests: dict[str, str] = field(default_factory=dict)
    document_frequency: Counter = field(default_factory=Counter)
    skipped: int = 0  # unreadable, unexaminable, binary or over-limit files, and folders that could not be listed
    full: bool = False  # a reading limit was reached, so part of the project is not here
    _postings: dict[str, list[int]] | None = field(default=None, repr=False, compare=False)
    _lengths: list[int] | None = field(default=None, repr=False, compare=False)

    def _prepare(self) -> None:
        """Inverted index, built once: each term lists the lines that contain it, in line order."""
        if self._postings is None or self._lengths is None or len(self._lengths) != len(self.lines):
            postings: dict[str, list[int]] = {}
            for position, line in enumerate(self.lines):
                for term in line.terms:
                    postings.setdefault(term, []).append(position)
            self._postings, self._lengths = postings, [sum(line.terms.values()) for line in self.lines]

    @property
    def average_length(self) -> float:
        self._prepare()
        return sum(self._lengths) / max(1, len(self.lines))

    def postings(self, term: str) -> list[int]:
        self._prepare()
        return self._postings.get(term, [])

    def length(self, position: int) -> int:
        self._prepare()
        return self._lengths[position]


def read_project(root: Path, exclude: frozenset[str] = frozenset()) -> tuple[list[tuple[str, bytes, str]], int]:
    """Text files below root as (relative path, bytes, text), sorted, plus a count of what was skipped.

    Never follows symlinks; bounded by file count, file size and total bytes; skips binary and
    non-UTF-8 files and what is not the project's own (`is_project_file`). A folder or file that
    cannot be read is counted, never dropped. In a project over the limits, tests are left out first.
    """
    found, skipped = [], 0

    def unreadable(_error: OSError) -> None:
        nonlocal skipped
        skipped += 1

    for directory, folders, names in os.walk(root, onerror=unreadable, followlinks=False):
        folders[:] = sorted(name for name in folders if _project_folder(name)
                            and (Path(directory) / name).relative_to(root).as_posix() not in exclude)
        for name in sorted(names):
            path = Path(directory) / name
            if not _project_text(name) or (relative := path.relative_to(root).as_posix()) in exclude:
                continue
            try:
                regular = stat.S_ISREG(os.lstat(path).st_mode)
            except OSError:
                skipped += 1  # listed but not examinable, e.g. in a folder without search permission
                continue
            if not regular:  # symlinks, devices and sockets are never read
                continue
            if any(unicodedata.category(char) in ("Cc", "Cs") for char in relative):
                skipped += 1  # a line break or undecodable byte in a name cannot be reported as path:line
                continue
            found.append((relative, path))
    files, total = [], 0
    for position in sorted(range(len(found)), key=lambda at: (reading_rank(found[at][0]), at)):
        relative, path = found[position]
        if len(files) >= MAX_FILES or total >= MAX_TOTAL_BYTES:
            skipped += 1
            continue
        raw = _read_capped(path)
        if raw is None or b"\0" in raw[:4096]:
            skipped += 1
            continue
        try:
            text = raw.decode("utf-8-sig")  # a byte order mark is not code
        except UnicodeDecodeError:
            skipped += 1
            continue
        total += len(raw)
        files.append((position, relative, raw, text))
    return [(relative, raw, text) for _, relative, raw, text in sorted(files, key=lambda item: item[0])], skipped


def build_index(root: Path, exclude: frozenset[str] = frozenset(),
                project: tuple[list[tuple[str, bytes, str]], int] | None = None) -> Index:
    """Index the project's lines; `project` is what `read_project` returned, when already read."""
    index = Index(root=root)
    files, index.skipped = project or read_project(root, exclude)
    index.full = index.skipped > 0 and (len(files) >= MAX_FILES or sum(len(raw) for _, raw, _ in files) >= MAX_TOTAL_BYTES)
    for relative, raw, text in files:
        index.digests[relative] = m.content_digest(raw)
        for number, content in enumerate(_lines(text), 1):
            terms = Counter(tokens(content))
            if terms:
                index.lines.append(Line(relative, number, printable(content.strip()[:200]), terms))
                index.document_frequency.update(set(terms))
    return index


def printable(text: str) -> str:
    """Project text on one safe line: a control character in it (ESC, a carriage return) becomes a space."""
    return text if text.isprintable() else "".join(" " if unicodedata.category(char) == "Cc" else char for char in text)


def base_forms(term: str) -> set[str]:
    """Plain-English endings removed: 'renews' -> renew, 'encrypted' -> encrypt, 'policies' -> policy."""
    forms = set()
    if term.endswith("ies") and len(term) > 4:
        forms.add(term[:-3] + "y")
    for suffix in ("ing", "ed", "es", "s"):
        if term.endswith(suffix) and len(term) - len(suffix) >= 3 and not term.endswith("ss"):
            forms.add(term[: -len(suffix)])
    if term.endswith("ed") and len(term) > 5:
        forms.add(term[:-1])  # "renamed" -> rename
    return forms - {term}


def expand(query: list[str]) -> dict[str, float]:
    """Query terms weighted 1.0, their base forms 0.9, plus 0.4 for the vocabulary of every concept the query touches."""
    weights = {term: 1.0 for term in query}
    for term in query:
        for form in base_forms(term):
            weights.setdefault(form, 0.9)
    for _, vocabulary in CONCEPTS.values():
        if vocabulary & set(query):
            for term in vocabulary:
                weights.setdefault(term, 0.4)
    return weights


def explain(matched: list[dict]) -> str:
    """'cookie, lifetime (fact); analytics (concept vocabulary)': why a candidate was found."""
    groups: dict[str, list[str]] = {}
    for item in matched:
        groups.setdefault(item["via"], []).append(item["term"] + (f" from {item['from']}" if "from" in item else ""))
    return "; ".join(f"{', '.join(terms)} ({via})" for via, terms in groups.items()) or "no shared term"


def concepts_of(terms) -> list[str]:
    return [key for key, (_, vocabulary) in CONCEPTS.items() if vocabulary & set(terms)]


def concepts_in(line: str) -> list[str]:
    """Concepts a line touches: a strong term, or two terms of one concept. Next to personal data,
    one special-category term ("weight", "height") or a web address (sending it to a third party)
    is enough: `{"email": user.email, "weight": user.weight_kg}` posted to "https://ads.example"."""
    return term_concepts(set(tokens(line)))


def term_concepts(terms: set[str]) -> list[str]:
    """`concepts_in` for text already split into terms, so a caller can tokenize a file once."""
    if terms.isdisjoint(CONCEPT_TERMS):
        return []
    telling = terms - NEEDS_PERSON
    if terms.isdisjoint(PERSON):
        telling -= {term for term, others in MEANS_ELSE.items() if terms & others}
    if not terms & YOUNG_PERSON:
        telling -= YOUNG
    found = {key for key, (_, vocabulary) in CONCEPTS.items()
             if (hits := vocabulary & telling) and (len(hits) >= 2 or hits & STRONG)}
    if "personal_data" in found:
        if CONCEPTS["special_category"][1] & terms:
            found.add("special_category")
        if terms & {"http", "https"}:
            found.add("third_party")
    return [key for key in CONCEPTS if key in found]


def search(index: Index, query: list[str], top: int = 3, k1: float = 1.2, b: float = 0.75) -> list[dict]:
    weights = expand(query)
    count, average = len(index.lines), index.average_length
    # Only lines holding a query term can score: walk their postings, adding each line's terms in
    # the same order as a full scan would, so scores (and ties) are identical to it.
    scores: dict[int, float] = {}
    for term, weight in weights.items():
        frequency_of = index.document_frequency[term]
        if not frequency_of:
            continue
        idf = math.log(1 + (count - frequency_of + 0.5) / (frequency_of + 0.5))
        for position in index.postings(term):
            frequency = index.lines[position].terms[term]
            length = index.length(position)
            scores[position] = scores.get(position, 0.0) + weight * idf * frequency * (k1 + 1) / (
                frequency + k1 * (1 - b + b * length / average))
    # A line sharing only concept vocabulary (gtag for "tracking") qualifies at its lower weight:
    # the same relatedness test apply uses, so every candidate can be pinned.
    scored = [(score, index.lines[position]) for position, score in scores.items() if score > 0]
    # The best `top` lines in the full-sort order, without sorting every scored line.
    scored = heapq.nsmallest(top, scored, key=lambda item: (-item[0], item[1].path, item[1].number))
    direct = set(query)
    return [{"location": f"{line.path}:{line.number}", "score": round(score, 2), "concepts": concepts_of(line.terms),
             "matched": [{"term": term, "via": "fact" if term in direct else "concept vocabulary"}
                         for term in sorted(weights) if term in line.terms],
             "snippet": line.text, "digest": index.digests[line.path]} for score, line in scored[:top]]


def _read_capped(path: Path) -> bytes | None:
    """At most MAX_FILE_BYTES of a regular file, never followed through a symlink; None when larger."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as handle:
        raw = handle.read(MAX_FILE_BYTES + 1)
    return None if len(raw) > MAX_FILE_BYTES else raw


def _declarations(path: Path) -> tuple[m.RevalidationInput, Path]:
    # Absolute first: the parent of a bare "declarations.json" is the current directory, not "..".
    path = Path(os.path.abspath(path))
    declared = r.load_input(path)
    root = path.parent.parent if declared.files_root == "project" else path.parent
    return declared, Path(os.path.realpath(root))


# What the tool itself writes beside the declarations: never project code, and imports are untrusted.
TOOL_OUTPUTS = ("eu-law.lock", "imports", "signatures", "runs.log")


def _own_files(path, root: Path, declared: m.RevalidationInput | None = None) -> frozenset[str]:
    """The declarations file and the tool's own outputs beside it, relative to the files root, when
    they lie inside it (when the files root is the declarations folder), and the declared copies of
    the law: an article's text is never evidence of what the code does."""
    declarations = Path(os.path.realpath(path))
    own = {item.file.path for item in declared.sources if item.file} if declared else set()
    for item in (declarations, *(declarations.parent / name for name in TOOL_OUTPUTS)):
        try:
            own.add(item.relative_to(root).as_posix())
        except ValueError:
            pass
    return frozenset(own)


def _lines(text: str) -> list[str]:
    """Split on newlines only, so numbers match editors and git; form feeds stay inside a line."""
    lines = [line[:-1] if line.endswith("\r") else line for line in text.split("\n")]
    return lines[:-1] if lines and lines[-1] == "" else lines


def _fact_query(fact: m.Fact) -> list[str]:
    # An unknown value (None) adds no "null" term to the query.
    value = "" if fact.value is None else fact.value if isinstance(fact.value, str) else json.dumps(fact.value)
    return tokens(f"{fact.key} {value}")


def _current_evidence(path: Path, declared: m.RevalidationInput) -> frozenset[str]:
    """Ids of declared evidence whose file still has its pinned digest, read as a run reads it:
    from the files root, never through a symlink."""
    current = set()
    try:
        with r._parent(Path(os.path.abspath(path))) as (parent_fd, _), r.files_root(declared, parent_fd) as root_fd:
            for selected in declared.evidence:
                if selected.path is None or selected.evidence.availability != "available":
                    continue
                try:
                    observed = r._read_file(root_fd, selected.path, limit=r.MAX_FILE_BYTES, retain=False)
                except r.RevalidationError:
                    continue  # too large to verify, so not current
                if observed.availability == "available" and observed.digest == selected.evidence.digest:
                    current.add(selected.evidence.id)
    except OSError:
        raise r.RevalidationError("unsafe-path") from None
    return frozenset(current)


def ground(path: str | os.PathLike, top: int = 3) -> dict:
    """Candidate code evidence for each assumed/unknown fact and each fact whose pinned evidence
    changed or is missing (stale), and touchpoints no fact covers."""
    path = Path(path)
    declared, root = _declarations(path)
    project = read_project(root, _own_files(path, root, declared))
    index = build_index(root, project=project)
    facts = {fact.id: fact for fact in m.scope_facts(declared.scope)}
    current = _current_evidence(path, declared)
    # Only the cited lines of unchanged files are accounted for: the rest of a cited file, and the
    # old line numbers of a changed one, may hold other touchpoints.
    cited = {ref for item in declared.evidence if item.evidence.id in current for ref in item.evidence.source_refs}
    unobservable = not_observable(declared.scope)
    sized = {fact.id for fact in declared.scope.size_and_sector}
    results, covered = [], set()
    for fact in facts.values():
        stale = any(identity not in current for identity in fact.evidence_ids)
        if fact.basis not in ("assumed", "unknown") and not fact.conflicts and not stale:
            continue
        observable = fact.id not in unobservable
        query = _fact_query(fact)
        candidates = search(index, query, top) if observable else []
        # A candidate found only through concept vocabulary (gtag for a cookie fact) does not show
        # the fact, so it stays listed as a touchpoint no fact covers.
        covered.update(item["location"] for item in candidates if any(match["via"] == "fact" for match in item["matched"]))
        results.append({"fact": fact.id, "key": fact.key, "basis": fact.basis, "observable": observable,
                        "slot": "size_and_sector" if fact.id in sized else None,
                        "stale": stale, "candidates": candidates,
                        "next": ("pinned evidence changed or is missing; " if stale else "")
                        + ("confirm a candidate with --apply, or ask the owner" if candidates
                           else "ask the owner; code cannot show this" if not observable
                           else "no code evidence found; ask the owner")})
    undeclared, accounted = [], covered | cited
    touching: dict[str, list[Line]] = {}
    for line in index.lines:
        for key in term_concepts(set(line.terms)):  # pr-check's rule, so both name the same lines
            touching.setdefault(key, []).append(line)
    for key, (label, _) in CONCEPTS.items():
        hits = sorted((line for line in touching.get(key, ()) if f"{line.path}:{line.number}" not in accounted),
                      key=lambda line: reading_rank(line.path))
        if hits:
            undeclared.append({"concept": key, "label": label, "count": len(hits),
                               "examples": [f"{line.path}:{line.number}  {line.text}" for line in hits[:3]]})
    # Data flows from the project graph: a candidate inside one carries its path, and a flow no
    # pinned evidence lies on is listed for review. Possible paths only; never a finding.
    from . import graph
    flows = graph.flows(graph.build_graph(root, project=project))
    for flow in flows:
        flow["covered"] = graph.covers(flow, cited)
    for result in results:
        for candidate in result["candidates"]:
            through = next((flow for flow in flows if graph.covers(flow, {candidate["location"]})), None)
            if through is not None:
                candidate["path"] = [{"name": hop["name"], "location": hop["location"]} for hop in through["hops"]]
                candidate["path_provenance"] = through["provenance"]
    return {"root": str(root), "files": len(index.digests), "skipped": index.skipped, "full": index.full,
            "facts": results, "undeclared": undeclared, "flows": flows}


SHOWN_FLOWS = 25  # in text; the most reliable and shortest come first


def format_ground(report: dict) -> str:
    lines = [f"indexed {report['files']} files under the files root ({report['skipped']} skipped)"]
    if report["full"]:
        lines.append(f"The project is over the reading limits ({MAX_FILES} files, {MAX_TOTAL_BYTES // 1024 ** 2} MB), so part "
                     "of it was not searched: code is read first, then documents and data, then tests.")
    for fact in report["facts"]:
        stale = ", pinned evidence changed or missing" if fact["stale"] else ""
        lines.append(f"\nfact {fact['fact']} ({fact['basis']}{stale}): {fact['key']}")
        if not fact["observable"]:
            lines.append("  organisational: code cannot show this; ask the owner"
                         + (" (declared under scope.size_and_sector; a fact about what the software does belongs in scope.technical)"
                            if fact.get("slot") == "size_and_sector" else ""))
        for item in fact["candidates"]:
            lines.append(f"  {item['location']}  score {item['score']}  [{', '.join(item['concepts']) or '-'}]  {item['snippet']}")
            lines.append("    matched: " + explain(item["matched"]))
            if "path" in item:
                lines.append(f"    path ({item['path_provenance']}): " + " → ".join(f"{hop['location']} {hop['name']}" for hop in item["path"]))
        if fact["observable"] and not fact["candidates"]:
            lines.append("  no code evidence found; ask the owner")
    if report["undeclared"]:
        lines.append("\npossible touchpoints no fact covers:")
        for item in report["undeclared"]:
            lines.append(f"  {item['label']} ({item['count']}): " + " | ".join(item["examples"]))
    uncovered = [flow for flow in report["flows"] if not flow["covered"]]
    if uncovered:
        lines.append("\ndata flows no fact covers (possible paths from static parsing):")
        from .graph import MAX_FLOWS, describe_flow
        lines += [f"  {describe_flow(flow)}" for flow in uncovered[:SHOWN_FLOWS]]
        if len(uncovered) > SHOWN_FLOWS:
            lines.append(f"  … and {len(uncovered) - SHOWN_FLOWS} more; --json lists them")
        if len(report["flows"]) == MAX_FLOWS:
            lines.append(f"  Only the first {MAX_FLOWS} flows are kept; there may be more.")
    lines.append("\nCandidates are search results, not findings. Confirm each before --apply; no output is a compliance conclusion.")
    return "\n".join(lines)


def _rewrite_pins(node, changes: dict[str, tuple[int, int]], top: bool = True) -> bool:
    """Move {id, revision} pins inside a record (not the record itself) to the new revisions."""
    changed = False
    if isinstance(node, dict):
        if not top and set(node) == {"id", "revision"} and node["id"] in changes and node["revision"] == changes[node["id"]][0]:
            node["revision"] = changes[node["id"]][1]
            return True
        for value in node.values():
            changed |= _rewrite_pins(value, changes, False)
    elif isinstance(node, list):
        for value in node:
            changed |= _rewrite_pins(value, changes, False)
    return changed


def _bump_pins(data, kinds: dict[str, tuple[int, int]]) -> None:
    """Move every pin to the new revisions and raise the revision of each record whose pins moved.

    A record that pins a changed record has changed too, so its own revision rises and the
    records pinning it follow, until nothing moves (`check --previous` then accepts the file).
    """
    changes = dict(kinds)
    while True:
        moved = {}
        for name, items in data.items():
            if name == "scope" or not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, dict) and _rewrite_pins(item, changes) and isinstance(item.get("revision"), int) \
                        and isinstance(item.get("id"), str) and item["id"] not in changes:
                    moved[item["id"]] = (item["revision"], item["revision"] + 1)
                    item["revision"] += 1
        if not moved:
            return
        changes.update(moved)


def code_evidence_id(relative: str) -> str:
    """The evidence id `ground --apply` gives the code file at `relative` (one record per path)."""
    return "evidence-code-" + hashlib.sha256(relative.encode()).hexdigest()[:16]


def _cited(node, identity: str, skip) -> bool:
    """Whether any value outside the record `skip` names the identifier."""
    if node is skip:
        return False
    if isinstance(node, dict):
        return any(_cited(value, identity, skip) for value in node.values())
    if isinstance(node, list):
        return any(_cited(value, identity, skip) for value in node)
    return node == identity


def apply(path: str | os.PathLike, fact_id: str, location: str, now: str | None = None, *,
          write: bool = True) -> m.RevalidationInput:
    """Mark one technical fact observed, pinned to a code line whose terms match the fact.

    Adds (or extends) a code-file evidence record with the file's digest, raises the fact's and
    the scope's revisions and updates every pin to them. The file is rewritten only if the result
    validates; with write=False nothing is written, so a caller can check several pins first.
    """
    path = Path(path)
    declared, root = _declarations(path)
    facts = {fact.id: fact for fact in m.scope_facts(declared.scope)}
    fact = facts.get(fact_id)
    if fact is None:
        raise r.RevalidationError("invalid-input")
    if fact.id in not_observable(declared.scope):
        raise GroundingError("not-observable")
    relative, _, number = location.rpartition(":")
    # ASCII decimal without leading zeros, as ground prints it: str.isdigit() alone also accepts
    # other scripts' digits and superscripts, which would store one line under several refs. No
    # indexed file has more than nine digits of lines, and int() refuses very long digit strings.
    if not relative or not (number.isascii() and number.isdigit()) or number.startswith("0") or len(number) > 9:
        raise GroundingError("bad-location")
    try:
        m.SourceFile(path=relative, digest="sha256:" + "0" * 64)
    except ValueError:
        raise GroundingError("bad-location") from None
    if relative in _own_files(path, root, declared):
        raise GroundingError("bad-location")  # neither the declarations nor the law text is code evidence
    target = root / relative
    if target.is_symlink() or not target.is_file() or os.path.realpath(target) != str(target):
        raise GroundingError("bad-location")
    raw = _read_capped(target)
    if raw is None:
        raise GroundingError("bad-location")
    text_lines = _lines(raw.decode("utf-8", errors="replace"))
    if not 1 <= int(number) <= len(text_lines):
        raise GroundingError("bad-location")
    shared = set(tokens(text_lines[int(number) - 1])) & set(expand(_fact_query(fact)))
    # One shared ordinary word ("page") is a coincidence; a concept term or two shared words is a match.
    if len(shared) < 2 and not shared & CONCEPT_TERMS:
        raise GroundingError("unrelated-line")
    now = now or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    digest = m.content_digest(raw)
    # Code evidence of this fact whose file changed or is gone is replaced by the new pin, so a
    # fact re-pinned to another file stops being stale.
    current = _current_evidence(path, declared)
    outdated = {item.evidence.id for item in declared.evidence
                if item.path and item.evidence.id == code_evidence_id(item.path)
                and item.evidence.id not in current and item.evidence.id in fact.evidence_ids}
    with r._parent(path) as (parent_fd, name):
        observed = r._read_file(parent_fd, name, limit=m.MAX_REQUEST_BYTES, retain=True)
    if observed.availability != "available":
        raise r.RevalidationError("unsafe-path")
    data = json.loads(observed.content)
    evidence_id = code_evidence_id(relative)
    selected = next((item for item in data.setdefault("evidence", []) if item["evidence"]["id"] == evidence_id), None)
    if selected is None:
        selected = {"path": relative, "evidence": {
            "id": evidence_id, "project_id": data["project_id"], "run_id": data["declaration_run_id"],
            "attempt_id": None, "kind": "source_code", "provenance": "observed", "digest": digest, "captured_at": now,
            "manifest_id": data["declaration_manifest_id"], "media_type": "text/plain", "redaction": "safe",
            "availability": "available", "retention_until": None, "source_refs": [], "browser_context": None}}
        data["evidence"].append(selected)
    # One record per file (one digest per path). When the file changed, the other facts pinned to
    # it were confirmed against bytes that no longer exist: they go back to assumed, to be grounded again.
    renewed = selected["evidence"]["digest"] != digest
    selected["evidence"].update(digest=digest, captured_at=now)
    revisions = {fact.id: (fact.revision, fact.revision + 1),
                 declared.scope.id: (declared.scope.revision, declared.scope.revision + 1)}
    scope = data["scope"]
    scope["revision"] += 1
    copies = [*scope.get("roles", []), *scope.get("size_and_sector", []), *scope.get("technical", [])]
    for activity in scope.get("activities", []):
        copies += [activity["lawful_basis"], *(item for key in ("roles", "recipients", "locations", "stores", "retention")
                                               for item in activity.get(key, []))]
    if renewed:
        selected["evidence"]["source_refs"] = []
        for copy in copies:
            if copy["id"] != fact.id and evidence_id in copy.get("evidence_ids", []):
                old = facts[copy["id"]].revision
                revisions[copy["id"]] = (old, old + 1)
                copy.update(revision=old + 1, basis="assumed",
                            evidence_ids=[item for item in copy["evidence_ids"] if item != evidence_id])
    if location not in selected["evidence"]["source_refs"]:
        selected["evidence"]["source_refs"].append(location)
    for copy in copies:
        if copy["id"] == fact.id:
            copy.update(revision=fact.revision + 1, basis="observed", observed_at=now,
                        evidence_ids=sorted((set(copy.get("evidence_ids", [])) - outdated) | {evidence_id}))
    # A dropped record that nothing else cites any more would only leave an unresolved evidence gap.
    data["evidence"] = [item for item in data["evidence"] if item["evidence"]["id"] not in outdated
                        or item["evidence"]["id"] == evidence_id or _cited(data, item["evidence"]["id"], item)]
    _bump_pins(data, revisions)
    record = m.RevalidationInput.model_validate(data)
    if not write:
        return record
    content = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    with r._parent(path) as (parent_fd, name):
        files.replace_existing(parent_fd, name, content)
    return record


class GroundingError(CodedError):
    pass
