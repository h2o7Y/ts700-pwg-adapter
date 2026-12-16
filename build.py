"""Build the standalone zip application from a fixed list of tracked files."""

from pathlib import Path
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
SOURCES = (
    "src/__main__.py",
    "src/bridge.py",
    "src/discovery.py",
    "src/prueba.pdf",
    "LICENSE",
    "README.md",
    "README.es.md",
)


def build(dest):
    with ZipFile(dest, "w") as archive:
        for relative in SOURCES:
            path = ROOT / relative
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Missing or invalid file: {relative}")
            # Fixed metadata and uncompressed files make builds byte-reproducible.
            entry = ZipInfo(path.name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, path.read_bytes())


if __name__ == "__main__":
    target = ROOT / "ts700-pwg-adapter.pyz"
    build(target)
    print(target)
