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

REGION_PATTERNS = {
    "pt": (
        (re.compile(r"\b(?:brazilian|brazil|brasil|brasileir[oa]|pt[-_ ]?br)\b|\[\s*br\s*\]", re.I), "pt-BR"),
        (re.compile(r"\b(?:portugal|european|pt[-_ ]?pt)\b|\[\s*pt\s*\]", re.I), "pt-PT"),
    ),
    "en": (
        (re.compile(r"\b(?:united states|american)\b", re.I), "en-US"),
        (re.compile(r"\b(?:united kingdom|british)\b", re.I), "en-GB"),
    ),
    "es": (
        (re.compile(r"\blatin america\b", re.I), "es-419"),
        (re.compile(r"\b(?:spain|españa)\b", re.I), "es-ES"),
    ),
    "fr": (
        (re.compile(r"\b(?:canada|canadian)\b", re.I), "fr-CA"),
        (re.compile(r"\bfrance\b", re.I), "fr-FR"),
    ),
}

def normalize_language(raw: str | None, title: str = "") -> str | None:
    if not raw or raw.lower() in {"und", "unk", "unknown", "none"}:
        return None
    value = raw.strip().replace("_", "-")
    low = value.lower()
    if low in ALIASES:
        normalized = ALIASES[low]
    else:
        parts = value.split("-")
        primary = parts[0].lower()
        base = ALIASES.get(primary, primary)
        if base is None:
            return None
        subtags = [base]
        index = 1
        if index < len(parts) and len(parts[index]) == 4 and parts[index].isalpha():
            subtags.append(parts[index].title())
            index += 1
        if index < len(parts) and (
            (len(parts[index]) == 2 and parts[index].isalpha())
            or (len(parts[index]) == 3 and parts[index].isdigit())
        ):
            subtags.append(parts[index].upper())
            index += 1
        subtags.extend(part.lower() for part in parts[index:])
        normalized = "-".join(subtags)
    regions = {region for pattern, region in REGION_PATTERNS.get(normalized, ()) if pattern.search(title)}
    if len(regions) == 1:
        return regions.pop()
    return normalized

def parse_language_list(value: str | None) -> list[str] | None:
    if value is None or not value.strip():
        return None
    return list(dict.fromkeys(x for x in (normalize_language(p.strip()) for p in value.split(",")) if x))
