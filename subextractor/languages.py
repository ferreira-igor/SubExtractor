from __future__ import annotations
import re

ALIASES = {
    "eng": "en", "en": "en", "english": "en",
    "por": "pt", "pt": "pt", "portuguese": "pt",
    "pob": "pt-BR", "pt-br": "pt-BR", "pt_br": "pt-BR", "ptbr": "pt-BR",
    "pt-pt": "pt-PT", "pt_pt": "pt-PT", "ptpt": "pt-PT",
    "spa": "es", "es": "es", "fre": "fr", "fra": "fr", "fr": "fr",
    "deu": "de", "ger": "de", "de": "de", "ita": "it", "jpn": "ja", "ja": "ja",
    "zho": "zh", "chi": "zh",
    "ara": "ar", "dan": "da", "fin": "fi", "fil": "tl", "heb": "he",
    "hin": "hi", "ind": "id", "kor": "ko", "may": "ms", "msa": "ms",
    "dut": "nl", "nld": "nl", "pol": "pl", "rus": "ru", "swe": "sv",
    "tam": "ta", "tel": "te", "tha": "th", "tur": "tr", "nor": "no",
    "ces": "cs", "cze": "cs", "ell": "el", "gre": "el", "hun": "hu",
    "ron": "ro", "rum": "ro", "ukr": "uk", "vie": "vi", "hrv": "hr",
    "srp": "sr", "bul": "bg", "und": None, "unk": None, "unknown": None,
}

REGION_PATTERNS = [
    (re.compile(r"\b(?:brazilian|brasil|brasileir[oa]|pt[-_ ]?br)\b", re.I), "pt-BR"),
    (re.compile(r"\b(?:portugal|european portuguese|pt[-_ ]?pt)\b", re.I), "pt-PT"),
]

def normalize_language(raw: str | None, title: str = "") -> str | None:
    if not raw or raw.lower() in {"und", "unk", "unknown", "none"}:
        return None
    value = raw.strip().replace("_", "-")
    low = value.lower()
    if low in ALIASES:
        normalized = ALIASES[low]
    else:
        parts = value.split("-")
        normalized = parts[0].lower()
        if len(parts) > 1 and len(parts[1]) in (2, 3):
            normalized += "-" + parts[1].upper()
    if normalized == "pt":
        for pattern, region in REGION_PATTERNS:
            if pattern.search(title):
                return region
    return normalized

def parse_language_list(value: str | None) -> list[str] | None:
    if value is None or not value.strip():
        return None
    return list(dict.fromkeys(x for x in (normalize_language(p.strip()) for p in value.split(",")) if x))
