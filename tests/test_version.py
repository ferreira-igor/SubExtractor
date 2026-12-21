from pathlib import Path
import tomllib

from subextractor import __version__


def test_package_version_matches_project_metadata():
    project_file = Path(__file__).parents[1] / "pyproject.toml"
    project = tomllib.loads(project_file.read_text(encoding="utf-8"))

    assert __version__ == project["project"]["version"] == "1.0.0"
