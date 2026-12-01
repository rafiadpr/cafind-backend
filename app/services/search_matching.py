import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime
from itertools import chain
from typing import Literal

MatchType = Literal["name", "review", "partial"]
REVIEW_PRIORITY = {"name": 0, "review": 1, "partial": 2}

_COMMON_WORDS = {
    "cafe", "kafe", "kedai", "warkop", "tempat", "yang",
    "untuk", "buat", "dengan", "dan", "di", "ke", "dari", "ada", "mau", "cari",
    "sambil", "bisa", "aku", "saya", "ingin", "for", "with", "and", "the", "a",
}
_GENERIC_NAME_WORDS = _COMMON_WORDS | {"kopi", "coffee"}
_SYNONYMS = (
    ("nugas", "belajar", "wfc", "laptop", "ngerjain tugas", "mengerjakan tugas", "kerja pakai laptop"),
    ("tenang", "hening", "sepi"),
    ("wifi", "wi-fi", "wi fi", "internet", "koneksi internet"),
    ("cepat", "kencang", "kenceng", "stabil", "lancar", "fast"),
    ("murah", "terjangkau", "hemat", "ramah kantong"),
    ("estetik", "aesthetic", "instagramable", "instagrammable"),
    ("meja", "mejanya", "meja kerja"),
    ("luas", "lebar", "lega", "lapang"),
    ("kopi", "coffee"),
)
_DATE_TERMS = (
    "ngedate", "nge-date", "nge date", "kencan", "romantis", "romantic",
    "date night", "bareng pasangan", "bersama pasangan", "bareng pacar",
)
_DATE_SUPPORT = (
    "suasana tenang", "suasananya tenang", "suasana yang tenang", "tempatnya tenang",
    "suasana nyaman", "suasananya nyaman", "suasana yang nyaman", "suasana cozy",
    "suasana hangat", "lampu redup",
)
_NEGATED_PREFIX = re.compile(
    r"\b(?:tidak|tak|nggak|ngga|enggak|gak|ga|kurang|bukan|jangan|not)"
    r"(?:\s+(?:cocok|pas|buat|untuk|terlalu|begitu|cukup|sangat|bisa|tempat|yang|very|really|for|a)){0,4}\s*$",
    re.IGNORECASE,
)
_REVIEW_CLAUSE = re.compile(
    r"[.!?;,\r\n]+|\s+\b(?:tapi|tetapi|namun|sedangkan|melainkan)\b\s+", re.IGNORECASE,
)


def _words(value: str) -> list[str]:
    return re.findall(r"[^\W_]+", value.casefold())


def _alternatives(terms: tuple[str, ...]) -> str:
    return "|".join(re.escape(term) for term in terms)


def _term_pattern(terms: tuple[str, ...]) -> re.Pattern:
    return re.compile(rf"\b(?:{_alternatives(terms)})\b", re.IGNORECASE)


_DATE_PATTERN = _term_pattern(_DATE_TERMS)
_DATE_SUPPORT_PATTERN = _term_pattern(_DATE_SUPPORT)


@dataclass(frozen=True)
class SearchIntent:
    text: str
    groups: tuple[tuple[str, ...], ...]
    date: bool

    @property
    def name_words(self) -> tuple[str, ...]:
        return tuple(word for word in _words(self.text) if word not in _GENERIC_NAME_WORDS)

    def matches_name(self, name: str) -> bool:
        query_words = self.name_words
        if not query_words or self.date:
            return False
        raw_name = _words(name)
        name_words = " ".join(word for word in raw_name if word not in _GENERIC_NAME_WORDS)
        phrase = " ".join(query_words)
        return raw_name == _words(self.text) or (len(phrase) >= 3 and f" {phrase} " in f" {name_words} ")

    def review_patterns(self) -> tuple[str, ...]:
        groups = ((_DATE_TERMS + _DATE_SUPPORT),) if self.date else self.groups
        # PostgreSQL uses \m and \M for word start and end.
        return tuple(rf"\m(?:{_alternatives(group)})\M" for group in groups)


def analyze_search_query(query: str) -> SearchIntent:
    normalized = " ".join(query.split())
    date = _DATE_PATTERN.search(normalized) is not None
    remaining = _DATE_PATTERN.sub(" ", normalized) if date else normalized
    words = tuple(word for word in _words(remaining) if word not in _COMMON_WORDS)
    groups = tuple(dict.fromkeys(
        next((group for group in _SYNONYMS if word in group), (word,))
        for word in words
    ))
    if date:
        normalized = " ".join(("kafe untuk kencan", *words))
    return SearchIntent(normalized, groups, date)


def review_cutoff(now: datetime, years: int) -> datetime:
    year = now.year - years
    return now.replace(
        year=year, day=min(now.day, monthrange(year, now.month)[1]),
        hour=0, minute=0, second=0, microsecond=0,
    )


def _affirmative_matches(pattern: re.Pattern, sentence: str) -> list[re.Match]:
    return [
        match for match in pattern.finditer(sentence)
        if not _NEGATED_PREFIX.search(sentence[:match.start()])
    ]


def find_review_match(
    intent: SearchIntent, group_patterns: tuple[re.Pattern, ...], review: str,
) -> tuple[MatchType, str] | None:
    best = None
    for line in _REVIEW_CLAUSE.split(review):
        sentence = " ".join(line.split())
        if not sentence:
            continue
        matches = [_affirmative_matches(pattern, sentence) for pattern in group_patterns]
        if intent.date:
            direct = _affirmative_matches(_DATE_PATTERN, sentence)
            if _DATE_PATTERN.search(sentence) and not direct:
                return None
            support = _affirmative_matches(_DATE_SUPPORT_PATTERN, sentence)
            if not direct and not support:
                continue
            kind: MatchType = "review" if direct and all(matches) else "partial"
            found = direct or support
        else:
            if not matches or not all(matches):
                continue
            kind = "review"
            found = list(chain.from_iterable(matches))
        if best is None or REVIEW_PRIORITY[kind] < REVIEW_PRIORITY[best[0]]:
            first = min(match.start() for match in found)
            start = sentence.rfind(" ", 0, max(0, first - 28)) + 1
            end = start + 145
            excerpt = sentence[start:end].strip()
            excerpt = ("…" if start else "") + excerpt + ("…" if end < len(sentence) else "")
            best = (kind, excerpt)
    return best


def review_group_patterns(intent: SearchIntent) -> tuple[re.Pattern, ...]:
    return tuple(_term_pattern(group) for group in intent.groups)
