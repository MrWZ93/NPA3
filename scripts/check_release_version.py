"""Check the version before tagging or verify a tagged checkout."""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.version_info import current_version, valid_release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-tag", action="store_true",
                        help="Require a clean checkout at the exact release tag")
    args = parser.parse_args()
    info = current_version()
    print(info.status_text)
    errors = []
    if not valid_release(info.release):
        errors.append("APP_VERSION must be a numeric X.Y.Z release")
    try:
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        heading = re.search(r"^##[ \t]+([^\s（(]+)", changelog, re.MULTILINE)
        if not heading or heading[1] != info.release:
            errors.append("First CHANGELOG.md version must match APP_VERSION")
    except (OSError, UnicodeError):
        errors.append("Cannot read CHANGELOG.md")
    if not info.commit:
        errors.append("Cannot verify Git checkout")
    if info.modified:
        errors.append("Tracked files have uncommitted changes")
    for tag in info.version_tags:
        if tag != f"v{info.release}":
            errors.append(f"Unexpected tag on HEAD: {tag} (expected v{info.release})")
    if args.require_tag and not info.is_release and not errors:
        errors.append(f"Missing required tag v{info.release} on HEAD")
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
