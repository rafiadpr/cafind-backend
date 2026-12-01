import re
from dataclasses import dataclass

from app.db.models import AspectEnum
from app.services.search_matching import (
    SearchIntent, analyze_search_query, find_review_match, review_group_patterns,
)


@dataclass(frozen=True)
class Criterion:
    intent: SearchIntent
    patterns: tuple[re.Pattern, ...]
    aspect: AspectEnum | None

    def excerpt(self, body: str) -> str | None:
        match = find_review_match(self.intent, self.patterns, body)
        return match[1] if match and match[0] == "review" else None


_FILTERS = {
    "wifi cepat": (AspectEnum.facility,
        r"\b(?:wi[- ]?fi|internet)(?:nya)?(?:\s+(?:di sini|di situ|di sana|cukup|sangat|lumayan|juga|yang)){0,3}"
        r"\s+(?:cepat|kencang|kenceng|ngebut|fast)\b|\b(?:fast|kencang|cepat)\s+wi[- ]?fi\b"),
    "harga murah": (AspectEnum.price,
        r"\b(?:harga(?:nya)?|prices?)(?:\s+(?:menu|makanan|dan|minuman(?:nya)?|kopi(?:nya)?|di sini|cukup|sangat|lumayan|juga|yang)){0,5}"
        r"\s+(?:murah|terjangkau|ramah(?: di)? kantong|bersahabat|affordable)\b|\b(?:murah meriah|ramah(?: di)? kantong)\b"),
    "suasana nyaman": (AspectEnum.ambience, r"\b(?:suasana(?:nya)?|tempat(?:nya)?)\s+(?:(?:sangat|cukup|yang)\s+)?(?:nyaman|cozy)\b"),
    "kopi enak": (AspectEnum.food_beverage, r"\b(?:kopi|coffee)(?:nya)?\s+(?:(?:juga|cukup|yang|sangat)\s+)?(?:enak|nikmat|mantap)\b"),
    "makanan enak": (AspectEnum.food_beverage, r"\b(?:makanan|menu)(?:nya)?\s+(?:(?:juga|cukup|yang|sangat)\s+)?(?:enak|lezat|nikmat)\b"),
    "tempat luas": (AspectEnum.facility, r"\b(?:tempat|ruangan|area)(?:nya)?\s+(?:(?:juga|cukup|yang|sangat)\s+)?(?:luas|lega|lapang)\b"),
    "parkir mudah": (AspectEnum.facility, r"\b(?:parkir(?:an)?(?:nya)?\s+(?:luas|mudah|lapang|lega)|gampang parkir|mudah parkir)\b"),
    "cocok kerja": (AspectEnum.facility, r"\b(?:(?:cocok|nyaman|enak|pas)\s+(?:buat|untuk)\s+(?:kerja|bekerja|wfc|nugas|mengerjakan tugas)|kerja (?:pakai|dengan) laptop)\b"),
    "ac dingin": (AspectEnum.facility, r"\bac(?:nya)?\s+(?:(?:cukup|sangat|yang)\s+)?(?:dingin|sejuk)\b"),
    "view bagus": (AspectEnum.ambience, r"\b(?:view|pemandangan)(?:nya)?\s+(?:(?:juga|cukup|yang|sangat)\s+)?(?:bagus|indah|cantik|keren)\b"),
}
_ASPECT_QUERIES = {
    "wifi": "wifi cepat", "price": "harga murah", "ambience": "suasana nyaman",
    "taste": "makanan enak", "food_beverage": "makanan enak",
    "facility": "fasilitas", "service": "pelayanan",
}


def compile_criterion(label: str) -> Criterion:
    normalized = " ".join(label.casefold().replace("wi-fi", "wifi").split())
    query = _ASPECT_QUERIES.get(normalized, normalized)
    intent = analyze_search_query(query)
    if query in _FILTERS:
        aspect, pattern = _FILTERS[query]
        return Criterion(intent, (re.compile(pattern, re.IGNORECASE),), aspect)
    return Criterion(intent, review_group_patterns(intent), None)
