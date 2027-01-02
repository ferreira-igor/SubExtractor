import re

ALIASES = {
    "eng":"en", "por":"pt", "spa":"es", "fra":"fr", "fre":"fr",
    "deu":"de", "ger":"de", "ita":"it", "jpn":"ja", "zho":"zh", "chi":"zh",
    "kor":"ko", "rus":"ru", "ara":"ar", "nld":"nl", "dut":"nl", "swe":"sv",
    "nor":"no", "nob":"nb", "nno":"nn", "dan":"da", "fin":"fi", "pol":"pl",
    "ces":"cs", "cze":"cs", "hun":"hu", "ron":"ro", "rum":"ro", "ell":"el",
    "gre":"el", "tur":"tr", "heb":"he", "tha":"th", "vie":"vi", "ind":"id",
    "ukr":"uk", "hrv":"hr", "srp":"sr", "bul":"bg", "cat":"ca", "glg":"gl",
    "baq":"eu", "eus":"eu", "ice":"is", "isl":"is", "may":"ms", "msa":"ms",
    "mal":"ml", "hin":"hi", "tam":"ta", "tel":"te", "kan":"kn", "fil":"fil",
    "slo":"sk", "slk":"sk", "slv":"sl", "lit":"lt", "lav":"lv", "est":"et",
    "nbl":"nr", "mac":"mk", "mkd":"mk", "kaz":"kk", "ben":"bn", "per":"fa",
    "fas":"fa", "khm":"km", "mon":"mn", "ewe":"ee", "bin":"bin",
}

def base_language(code: str) -> str:
    code = (code or "und").lower().replace("_", "-").split("-", 1)[0]
    return ALIASES.get(code, code if code else "und")

def identify_language(language: str, ietf: str, title: str) -> str:
    language = (language or "").lower().replace("_", "-")
    ietf = (ietf or "").lower().replace("_", "-")
    title = (title or "").lower()
    base, script, region = "und", "", ""
    infer_from_title = False

    legacy = re.match(r"^([a-z]{2,3})(?:-([a-z]{4}))?(?:-([a-z]{2}|[0-9]{3}))?$", language)
    if legacy:
        base = base_language(legacy.group(1))
        script = legacy.group(2) or ""
        region = legacy.group(3) or ""

    tag = re.match(r"^([a-z]{2,3})(?:-([a-z]{4}))?(?:-([a-z]{2}|[0-9]{3}))?", ietf)
    if tag:
        ietf_base = base_language(tag.group(1))
        if base == "und":
            base = ietf_base
        if ietf_base == base:
            script = script or (tag.group(2) or "")
            ietf_region = tag.group(3) or ""
            if not region and ietf_region:
                region = ietf_region
                if ietf_region.isdigit() and len(ietf_region) == 3:
                    # Preserve the UN M.49 region unless a known title-derived
                    # regional variant (e.g. Brazilian Portuguese) is clearer.
                    infer_from_title = True

    if (not script and not region) or infer_from_title:
        if base == "pt":
            if re.search(r"(brazil|brasil|brasileir|portuguese[\s_-]*\[?br\]?|portugu[eê]s[\s_-]*\[?br\]?|portugu[eê]s[\s_-]*brasileir)", title):
                region = "BR"
            elif re.search(r"(portugal|iberian|portuguese[\s_-]*\[?pt\]?|portugu[eê]s[\s_-]*\[?pt\]?)", title):
                region = "PT"
        elif base == "es":
            if re.search(r"(latin[\s_-]*america|latin[\s_-]*american|latam|latinoam[eé]rica|latinoamericano|spanish[\s_-]*\[?lat\]?)", title):
                region = "419"
            elif re.search(r"(spain|espa[nñ]a|castell[aá]n|castellano|european[\s_-]*spanish|spanish[\s_-]*\[?esp\]?|espa[nñ]ol[\s_-]*de[\s_-]*espa[nñ]a)", title):
                region = "ES"
        elif base == "fr":
            if re.search(r"(canada|canadian|qu[eé]bec|quebec|fran[cç]ais[\s_-]*\[?ca\]?)", title):
                region = "CA"
            elif re.search(r"(france|metropolitan|fran[cç]ais[\s_-]*\[?fr\]?)", title):
                region = "FR"
        elif base == "en":
            if re.search(r"(united[\s_-]*states|\busa\b|\bus\b|american|english[\s_-]*\[?us\]?)", title):
                region = "US"
            elif re.search(r"(united[\s_-]*kingdom|\buk\b|\bgb\b|british|english[\s_-]*\[?uk\]?)", title):
                region = "GB"
            elif re.search(r"(australian|english[\s_-]*\[?au\]?)", title):
                region = "AU"
            elif re.search(r"(canadian|english[\s_-]*\[?ca\]?)", title):
                region = "CA"
        elif base == "zh":
            if "cantonese" in title:
                base = "yue"
                if re.search(r"(traditional|繁體|繁体)", title): script = "Hant"
            elif re.search(r"(simplified|简体|简体中文)", title):
                script = "Hans"
                if re.search(r"(singapore|新加坡)", title): region = "SG"
            elif re.search(r"(traditional|繁體|繁体|繁體中文)", title):
                script = "Hant"
                if "hong kong" in title: region = "HK"
                elif "taiwan" in title: region = "TW"
            elif "hong kong" in title: script, region = "Hant", "HK"
            elif "taiwan" in title: script, region = "Hant", "TW"
        elif base == "hi" and re.search(r"(latin|romanized|romanis[eé]d)", title):
            script = "Latn"
        elif base == "sr":
            if re.search(r"(latin|latn)", title): script = "Latn"
            if re.search(r"(cyrillic|cyrl)", title): script = "Cyrl"
        elif base == "nl" and re.search(r"(flemish|belgian[\s_-]*dutch|dutch[\s_-]*\(belgium\))", title):
            region = "BE"
        elif base == "ms" and "bahasa malaysia" in title:
            region = "MY"
        elif base == "id" and re.search(r"(^|[^a-z])indonesia([^a-z]|$)", title):
            region = "ID"
    elif base == "zh" and not region:
        if "hong kong" in title: region = "HK"
        elif "taiwan" in title: region = "TW"
        elif "singapore" in title and script == "Hans": region = "SG"

    return base + (f"-{script.title()}" if script else "") + (f"-{region.upper()}" if region else "")

def select_language_candidates(candidates: list[dict], requested: list[str]) -> list[dict]:
    if not requested:
        return candidates
    selected = []
    for req in requested:
        if "-" in req:
            exact = [c for c in candidates if c["language"].lower() == req.lower()]
            if exact:
                selected.extend(exact)
            else:
                base = req.split("-", 1)[0].lower()
                # A regional request may fall back only to a neutral base
                # language. Never reinterpret a known conflicting region
                # (for example pt-PT) as the requested pt-BR variant.
                selected.extend(
                    c for c in candidates
                    if c["language"].lower() == base
                )
        else:
            selected.extend(c for c in candidates if c["language"].lower() == req.lower() or c["language"].lower().startswith(req.lower() + "-"))
    seen = set()
    result = []
    for item in candidates:
        if any(item is x for x in selected) and id(item) not in seen:
            result.append(item); seen.add(id(item))
    return result
