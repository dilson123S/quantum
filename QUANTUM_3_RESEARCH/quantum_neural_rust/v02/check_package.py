"""Portable file check with stdlib only."""

from pathlib import Path
import hashlib, json


def digest(f):
    with f.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((Path(__file__).parent / "manifest.json").read_bytes())
    for k, h in manifest["sha256"].items():
        target = (root / k).resolve()
        if not target.is_relative_to(root) or digest(target) != h:
            raise ValueError(k)
    print("PASS", len(manifest["sha256"]), "verified files")
