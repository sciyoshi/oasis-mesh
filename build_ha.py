"""Build a clean, portable custom-component archive with an explicit allowlist."""

import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
COMPONENT = Path("custom_components/oasis_mesh")
FILES = (
    "__init__.py",
    "api.py",
    "config_flow.py",
    "const.py",
    "inventory.py",
    "light.py",
    "mesh.py",
    "models.py",
    "transport.py",
    "manifest.json",
    "strings.json",
    "translations/en.json",
)


def build() -> Path:
    manifest = json.loads((ROOT / COMPONENT / "manifest.json").read_text())
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    target = output / f"oasis-{manifest['version']}.zip"
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for item in FILES:
            path = COMPONENT / item
            archive.write(ROOT / path, path)
        archive.write(ROOT / "README.md", "HOME_ASSISTANT.md")
    return target


if __name__ == "__main__":
    print(build())
