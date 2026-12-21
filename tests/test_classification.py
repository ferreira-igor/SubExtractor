from subextractor.classification import classify_track
from subextractor.probe import _track_from_metadata


def test_title_hints_override_false_or_missing_flags():
    cases = [
        ("English SDH", "sdh"),
        ("English HOH", "sdh"),
        ("English Hearing Impaired", "sdh"),
        ("English Hard of Hearing", "sdh"),
        ("English Closed Captions", "sdh"),
        ("English [CC]", "sdh"),
        ("English Forced", "forced"),
        ("English Foreign Parts Only", "forced"),
        ("English Foreign Dialogue", "forced"),
    ]
    for title, kind in cases:
        result = classify_track(title, {"forced_track": False, "hearing_impaired": False}, {})
        assert result[kind][0] is True, title
        assert result[kind][1].startswith("title contains"), title


def test_positive_metadata_flag_has_priority_over_title():
    result = classify_track("English", {"hearing_impaired": True, "forced_track": True}, {})
    assert result["sdh"] == (True, "metadata flag")
    assert result["forced"] == (True, "metadata flag")


def test_false_positive_resistance_for_short_tokens():
    result = classify_track("English High Quality", {}, {})
    assert result["sdh"] == (False, None)
    assert result["forced"] == (False, None)


def test_probe_records_classification_origin():
    track = _track_from_metadata(
        {"index": 7, "codec_type": "subtitle", "codec_name": "subrip", "disposition": {}},
        {"id": 12, "codec": "SubRip/SRT", "properties": {
            "language_ietf": "en", "track_name": "English Hearing Impaired",
            "hearing_impaired": False, "forced_track": False,
        }},
        0,
    )
    assert track.sdh is True
    assert track.forced is False
    assert track.classification_sources["sdh"] == "title contains 'Hearing Impaired'"
    assert track.classification_sources["forced"] is None
