import re

def truth(value) -> bool:
    return str(value).lower() in {"true", "1", "yes"}

def classify_track(title: str, forced_flag=False, sdh_flag=False, commentary_flag=False) -> dict:
    title = (title or "").lower()
    forced = truth(forced_flag)
    sdh = truth(sdh_flag)
    commentary = truth(commentary_flag)
    forced |= bool(re.search(r"(^|[^a-z])(forced|force|for[cç]ad[oa]s?)([^a-z]|$)", title))
    sdh |= bool(re.search(r"(sdh|hearing[\s_-]*impaired|hard[\s_-]*of[\s_-]*hearing|closed[\s_-]*caption)", title))
    sdh |= bool(re.search(r"(^|[^a-z0-9])cc([^a-z0-9]|$)", title))
    commentary |= bool(re.search(r"(commentary|director.?s[\s_-]*commentary|coment[aá]rio)", title))
    lyrics = bool(re.search(r"(^|[^a-z])(lyrics?|karaoke|songs?)([^a-z]|$)|letras[\s_-]*(de[\s_-]*)?m[uú]sica", title))
    signs = bool(re.search(r"(^|[^a-z])(signs?|on[\s_-]*screen[\s_-]*text)([^a-z]|$)", title))
    forced |= lyrics or signs
    return {"forced": forced, "sdh": sdh, "commentary": commentary, "lyrics": lyrics, "signs": signs}

def skip_reasons(track: dict, args, codec: str) -> list[str]:
    reasons = []
    if args.no_sdh and track["sdh"]: reasons.append("SDH disabled by --no-sdh")
    if args.no_forced and track["forced"]: reasons.append("Forced disabled by --no-forced")
    if args.no_commentary and track["commentary"]: reasons.append("Commentary disabled by --no-commentary")
    if args.no_ocr and codec in {"S_HDMV/PGS", "S_VOBSUB"}:
        reasons.append("Image-based subtitle ignored by --no-ocr")
    return reasons
