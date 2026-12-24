from pathlib import Path
from subextractor.naming import output_path, existing_sidecar, safe_stem

def test_filename_and_sanitization(tmp_path):
    video = tmp_path / 'Movie: Action?.mkv'
    assert safe_stem(video.stem) == 'Movie_ Action_'
    assert output_path(video, 'pt-BR', True, False, 'ass').name == 'Movie_ Action_.pt-BR.sdh.ass'

def test_existing_sidecar_uses_sanitized_video_stem(tmp_path):
    video = tmp_path / 'Movie: Action?.mkv'
    existing = tmp_path / 'Movie_ Action_.pt-BR.ass'
    existing.touch()
    assert existing_sidecar(video, 'pt-BR', False, False) == existing

def test_existing_extension_independent_and_flags(tmp_path):
    video = tmp_path / 'Filme.mkv'
    existing = tmp_path / 'Filme.pt-BR.ass'
    existing.touch()
    assert existing_sidecar(video, 'pt-BR', False, False) == existing
    assert existing_sidecar(video, 'pt-BR', True, False) is None
    (tmp_path / 'Filme.pt-BR.forced.vtt').touch()
    assert existing_sidecar(video, 'pt-BR', False, True).suffix == '.vtt'

def test_generic_language_matches_any_existing_region(tmp_path):
    video = tmp_path / 'Filme.mkv'
    brazilian = tmp_path / 'Filme.pt-BR.srt'
    brazilian.touch()
    assert existing_sidecar(video, 'pt-PT', False, False, {'pt'}) == brazilian
    assert existing_sidecar(video, 'pt-PT', False, False) is None
    assert existing_sidecar(video, 'pt-BR', False, False, {'pt-PT'}) == brazilian
