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

def test_brazil_title_identifies_brazilian_portuguese():
    assert normalize_language('pt', 'Portuguese (Brazil)') == 'pt-BR'
    assert normalize_language('por', 'Brazil') == 'pt-BR'
    assert normalize_language('pt', 'Brazilian Portuguese') == 'pt-BR'
    assert normalize_language('pt', 'Brazilwood') == 'pt'
    assert normalize_language('pt-PT', 'Brazil') == 'pt-PT'
    assert normalize_language('en', 'Brazil') == 'en'

def test_brazil_title_does_not_merge_with_generic_portuguese():
    tracks = [t(0, lang='por'), t(1, lang='por', title='Portuguese (Brazil)')]
    chosen = select_tracks(tracks, Filters(languages=['pt']))

    assert [(track.stream_index, track.language) for track in chosen] == [(0, 'pt'), (1, 'pt-BR')]

def test_title_region_hints_for_multiple_languages():
    cases = [
        ('pt', 'Portuguese[BR]', 'pt-BR'),
        ('por', 'Portuguese [BR]', 'pt-BR'),
        ('pt', 'Portuguese[PT]', 'pt-PT'),
        ('pt', 'European', 'pt-PT'),
        ('en', 'United States', 'en-US'),
        ('en', 'United Kingdom', 'en-GB'),
        ('es', 'Spanish (Latin America)', 'es-419'),
        ('es', 'español de España', 'es-ES'),
        ('fr', 'French (Canada)', 'fr-CA'),
        ('fr', 'French (France)', 'fr-FR'),
    ]
    for language, title, expected in cases:
        assert normalize_language(language, title) == expected

def test_region_title_hints_do_not_override_explicit_or_conflicting_metadata():
    assert normalize_language('pt-PT', 'Portuguese[BR]') == 'pt-PT'
    assert normalize_language('en-GB', 'United States') == 'en-GB'
    assert normalize_language('pt', 'Brazil / Portugal') == 'pt'
    assert normalize_language('es', 'Spain / Latin America') == 'es'
    assert normalize_language('pt', 'Great Britain') == 'pt'
    assert normalize_language('en', 'USAward') == 'en'

def test_language_tags_preserve_script_and_normalize_base_aliases():
    assert normalize_language('eng-US') == 'en-US'
    assert normalize_language('por-BR') == 'pt-BR'
    assert normalize_language('zh-Hant-TW') == 'zh-Hant-TW'
    assert normalize_language('pt-Brah', 'português brasileiro') == 'pt-Brah'
    assert normalize_language('es-419') == 'es-419'
    assert normalize_language('en-u-ca-gregory') == 'en-u-ca-gregory'
    assert parse_language_list('eng-US,por-BR') == ['en-US', 'pt-BR']

def test_portuguese_bracket_region_remains_separate_from_generic():
    tracks = [t(0, lang='por'), t(1, lang='por', title='Portuguese[BR]')]
    chosen = select_tracks(tracks, Filters(languages=['pt']))

    assert [(track.stream_index, track.language) for track in chosen] == [(0, 'pt'), (1, 'pt-BR')]

def test_spanish_region_titles_are_selected_separately():
    tracks = [
        t(0, lang='spa', title='Spanish (Latin America)'),
        t(1, lang='spa', title='Spanish (Spain)'),
    ]
    chosen = select_tracks(tracks, Filters(languages=['es']))

    assert [track.language for track in chosen] == ['es-419', 'es-ES']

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

def test_unknown_codec_is_ignored():
    track = t(0, lang='eng', codec='unknown')
    selected = select_tracks([track], Filters(languages=['en']))
    assert selected == []
    assert track.decision == 'skipped: unknown subtitle codec'
