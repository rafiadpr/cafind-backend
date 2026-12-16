import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime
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
_NEGATORS = r"tidak|tak|nggak|ngga|ngak|enggak|engga|gak|ga|gk|tdk|kurang|bukan|jangan|belum|not"
_WIFI = r"(?:wi[- ]?fi|internet)(?:[- ]?nya)?"
_FAST_WIFI = (
    rf"{_WIFI}(?:\s+(?:di sini|di situ|di sana|cukup|sangat|lumayan|juga|yang)){{0,3}}"
    r"\s+(?:cepat|kencang|kenceng|ngebut|fast)"
    rf"|(?:fast|kencang|cepat)\s+{_WIFI}"
)
_CRITERIA = {
    ("wifi tidak lambat", "wifi", "wifinya", "wi-fi", "wi-finya", "wi fi", "wi finya", "internet", "internetnya"): (
        rf"{_FAST_WIFI}|{_WIFI}(?:\s+(?:di sini|di situ|di sana|juga|yang)){{0,3}}"
        r"\s+(?:tidak|tak|nggak|ngga|ngak|enggak|engga|gak|ga|gk|tdk|not)"
        r"(?:\s+(?:terlalu|begitu))?\s+(?:lambat|lemot|lelet|slow)"
    ),
    ("wifi cepat", "wifi", "wifinya", "wi-fi", "wi-finya", "wi fi", "wi finya", "internet", "internetnya"): _FAST_WIFI,
    ("harga murah", "harga", "harganya", "price", "prices", "murah meriah", "ramah kantong", "ramah di kantong"): (
        r"(?:harga(?:nya)?|prices?)(?:\s+(?:menu|makanan|dan|minuman(?:nya)?|kopi(?:nya)?|di sini"
        r"|cukup|sangat|lumayan|juga|yang)){0,5}\s+"
        r"(?:murah|terjangkau|ramah(?: di)? kantong|bersahabat|affordable|murce|murmer)"
        r"|murah meriah|ramah(?: di)? kantong"
    ),
    ("meja luas", "meja", "mejanya"): (
        r"meja(?: kerja)?(?:nya)?\s+(?:(?:juga|cukup|sangat|yang)\s+){0,2}(?:luas|lega|lebar|lapang)"
    ),
}
_CRITERION_ALIASES = {
    "negated_wifi": ("wifi tidak lambat", r"(?:wifi|internet)\s+(?:tidak|tak|nggak|gak|ga|tdk)\s+(?:lambat|lemot|lelet)"),
    "fast_wifi": ("wifi cepat", r"(?:wifi|internet)\s+(?:cepat|kencang|kenceng|ngebut|fast)"),
    "affordable": ("harga murah", r"harga\s+(?:murah|terjangkau|murce|murmer)"),
    "wide_table": ("meja luas", r"meja\s+(?:luas|lega|lebar|lapang)"),
}
_CRITERION_QUERY = re.compile(r"\b(?:" + "|".join(
    rf"(?P<{alias}>{pattern})" for alias, (_, pattern) in _CRITERION_ALIASES.items()
) + r")\b")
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
    rf"\b(?:{_NEGATORS})"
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
    remaining_for_groups = re.sub(r"\bwi[- ]fi\b", "wifi", remaining.casefold())
    criteria = tuple(
        _CRITERION_ALIASES[match.lastgroup][0] for match in _CRITERION_QUERY.finditer(remaining_for_groups)
    )
    remaining = _CRITERION_QUERY.sub(" ", remaining_for_groups)
    words = tuple(word for word in _words(remaining) if word not in _COMMON_WORDS)
    groups = tuple(dict.fromkeys(
        [group for group in _CRITERIA if group[0] in criteria]
        + [next((group for group in _SYNONYMS if word in group), (word,)) for word in words]
    ))
    if date:
        normalized = " ".join(("kafe untuk kencan", *criteria, *words))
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
            found = (direct or support)[:1]
            if kind == "review":
                found.extend(group[0] for group in matches)
        else:
            if not matches or not all(matches):
                continue
            kind = "review"
            found = [group[0] for group in matches]
        if best is None or REVIEW_PRIORITY[kind] < REVIEW_PRIORITY[best[0]]:
            first = min(match.start() for match in found)
            start = sentence.rfind(" ", 0, max(0, first - 28)) + 1
            end = max(start + 145, max(match.end() for match in found))
            excerpt = sentence[start:end].strip()
            excerpt = ("…" if start else "") + excerpt + ("…" if end < len(sentence) else "")
            best = (kind, excerpt)
    return best


def review_group_patterns(intent: SearchIntent) -> tuple[re.Pattern, ...]:
    return tuple(
        re.compile(rf"\b(?:{_CRITERIA[group]})\b", re.IGNORECASE)
        if group in _CRITERIA else _term_pattern(group)
        for group in intent.groups
    )
