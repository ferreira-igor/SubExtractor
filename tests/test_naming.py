from pathlib import Path
from subextractor.naming import output_path, existing_sidecar, safe_stem

def test_filename_and_sanitization(tmp_path):
    video = tmp_path / 'Movie: Action?.mkv'
    assert safe_stem(video.stem) == 'Movie_ Action_'
    assert output_path(video, 'pt-BR', True, False, 'ass').name == 'Movie_ Action_.pt-BR.sdh.ass'

def test_existing_extension_independent_and_flags(tmp_path):
    video = tmp_path / 'Filme.mkv'
    existing = tmp_path / 'Filme.pt-BR.ass'
    existing.touch()
    assert existing_sidecar(video, 'pt-BR', False, False) == existing
    assert existing_sidecar(video, 'pt-BR', True, False) is None
    (tmp_path / 'Filme.pt-BR.forced.vtt').touch()
    assert existing_sidecar(video, 'pt-BR', False, True).suffix == '.vtt'
