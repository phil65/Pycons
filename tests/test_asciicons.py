"""Tests of the file-type icons."""

from typing import TYPE_CHECKING, Any

import fsspec
import pytest
from upath import UPath

from pycons.asciicons import AsciiIcon, get_path_ascii_icon


if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("name", "icon"),
    [
        ("script.py", AsciiIcon.PYTHON),
        ("README.MD", AsciiIcon.TXT),
        ("archive.tar.gz", AsciiIcon.ARCHIVE),
        ("unknown.xyz", AsciiIcon.FILE),
        ("noext", AsciiIcon.FILE),
        (".bashrc", AsciiIcon.HIDDEN),
        # Regression: names in EXTENSION_MAP were shadowed by the hidden-file rule
        (".gitignore", AsciiIcon.GIT),
        (".env", AsciiIcon.ENV),
        ("data.json", AsciiIcon.JSON),
        ("uv.lock", AsciiIcon.LOCK),
        # Regression: only ".dockerfile" and "*.dockerfile" were known
        ("Dockerfile", AsciiIcon.DOCKERFILE),
        ("Dockerfile.dev", AsciiIcon.DOCKERFILE),
        ("Containerfile", AsciiIcon.DOCKERFILE),
        ("dockerfile.py", AsciiIcon.PYTHON),
        ("dockerfiles", AsciiIcon.FILE),
    ],
)
def test_path_ascii_icon(tmp_path: Path, name: str, icon: AsciiIcon) -> None:
    path = tmp_path / name
    path.write_text("")
    assert get_path_ascii_icon(path) == icon


class FailingFileSystem(fsspec.AbstractFileSystem):
    """Stand-in for a remote file system whose server answers every request with an error."""

    protocol = "failing"

    def info(self, path: str, **kwargs: Any) -> dict[str, Any]:
        msg = "401 Unauthorized"
        raise RuntimeError(msg)

    ls = info


@pytest.mark.filterwarnings("ignore:UPath 'failing' filesystem not explicitly implemented")
def test_path_ascii_icon_goes_by_the_name_if_the_server_fails() -> None:
    """Regression: the server's error was raised."""
    fsspec.register_implementation("failing", FailingFileSystem, clobber=True)
    path = UPath("failing://bucket/script.py")
    with pytest.raises(RuntimeError, match="401"):
        path.stat()
    assert get_path_ascii_icon(path) == AsciiIcon.PYTHON
    assert get_path_ascii_icon(path.with_name("unknown.xyz")) == AsciiIcon.FILE


def test_ascii_icon_has_no_aliases() -> None:
    """Every AsciiIcon member must have a distinct emoji (no Enum aliases)."""
    assert len(AsciiIcon) == len(AsciiIcon.__members__)
    assert AsciiIcon.JSON.name == "JSON"
    assert AsciiIcon.LOCK.name == "LOCK"


def test_path_ascii_icon_dir_and_symlink(tmp_path: Path) -> None:
    assert get_path_ascii_icon(tmp_path) == AsciiIcon.FOLDER
    (tmp_path / "target.py").write_text("")
    link = tmp_path / "link.py"
    try:
        link.symlink_to(tmp_path / "target.py")
    except OSError:  # Windows without the symlink privilege
        pytest.skip("symlinks not available")
    assert get_path_ascii_icon(str(link)) == AsciiIcon.SYMLINK
