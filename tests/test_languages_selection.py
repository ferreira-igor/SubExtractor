from subextractor.languages import normalize_language, parse_language_list
from subextractor.models import SubtitleTrack
from subextractor.selection import Filters, select_tracks

def t(i, lang='eng', title='', codec='subrip', default=0, forced=0, sdh=0):
    return SubtitleTrack(i, codec, lang, title, {'default': default}, normalize_language(lang, title), bool(forced), bool(sdh), codec in {'hdmv_pgs_subtitle','dvd_subtitle'}, 'commentary' in title.lower(), any(x in title.lower() for x in ('signs','songs','karaoke')), bool(default))

def test_language_normalization_and_regions():
    assert normalize_language('eng') == 'en'
    assert normalize_language('por') == 'pt'
    assert normalize_language('pt', 'Brazilian Portuguese') == 'pt-BR'
    assert normalize_language('pt', 'European Portuguese') == 'pt-PT'
    assert parse_language_list('en,pt,pt-BR,por') == ['en', 'pt', 'pt-BR']

def test_filters_forced_sdh_commentary_signs():
    tracks = [t(0, forced=1), t(1, sdh=1), t(2, title='Director Commentary'), t(3, title='Signs and Songs'), t(4)]
    selected = select_tracks(tracks, Filters(include_forced=False, include_sdh=False))
    assert [x.stream_index for x in selected] == [4]
    assert 'forced' in tracks[0].decision
    assert 'SDH' in tracks[1].decision
    assert 'commentary' in tracks[2].decision
    assert 'signs' in tracks[3].decision

def test_duplicate_preference_order():
    tracks = [t(0, codec='hdmv_pgs_subtitle', default=1), t(1, codec='subrip', default=0, forced=1),
              t(2, codec='subrip', default=1), t(3, codec='subrip', default=0, sdh=1)]
    chosen = select_tracks(tracks, Filters(exclude_commentary=False, exclude_signs=False))
    assert len(chosen) == 1
    assert chosen[0].stream_index == 2
    assert tracks[0].decision.startswith('skipped: duplicate')

def test_unknown_language_mode():
    track = t(0, lang=None)
    assert not select_tracks([track], Filters(unknown_language='ignore'))
    track = t(0, lang=None)
    assert select_tracks([track], Filters(unknown_language='extract'))[0].language == 'und'
