"""Package a specific Git tree and verify its extraction without using checkout bytes."""

import argparse
import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

ARCHIVE_NAME = "sql-optimizer-lab-v0.1.0-source.zip"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
WINDOWS_DEVICES = re.compile(r"(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)")


def git(*arguments):
    return subprocess.run(
        ["git", "-C", PROJECT_ROOT, *arguments], check=True, stdout=subprocess.PIPE
    ).stdout


def committed_files(commit):
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or git(
        "rev-parse", "--verify", f"{commit}^{{commit}}"
    ).decode("ascii").strip() != commit:
        raise ValueError("Supply the full 40-character source commit SHA.")

    files = {}
    portable_paths = {}
    for entry in git("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
        if not entry:
            continue
        metadata, raw_name = entry.split(b"\t", 1)
        mode, kind, object_id = metadata.decode("ascii").split()
        name = raw_name.decode("utf-8")
        path = PurePosixPath(name)
        if kind != "blob" or mode not in {"100644", "100755"}:
            raise ValueError(f"Only regular committed files can be packaged: {name}")
        if path.is_absolute() or path.as_posix() != name or any(
            part.casefold() in {"..", ".git", ".env", ".venv", "__pycache__"}
            or part.rstrip(" .") != part
            or WINDOWS_DEVICES.match(part)
            or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
            for part in path.parts
        ):
            raise ValueError(f"Unsafe or nonportable archive path: {name}")
        for component in (path, *path.parents):
            spelling = component.as_posix()
            folded = spelling.casefold()
            if portable_paths.setdefault(folded, spelling) != spelling:
                raise ValueError(f"Case-insensitive archive path collision: {name}")
        files[name] = (int(mode, 8), git("cat-file", "blob", object_id))
    if not files:
        raise ValueError("The chosen source commit has no files.")
    return dict(sorted(files.items()))


def package_source(commit, output, extract=None):
    files = committed_files(commit)
    if extract is not None and extract.exists():
        raise FileExistsError(f"Extraction requires a new directory: {extract}")
    output.mkdir(parents=True, exist_ok=False)
    archive_path = output / ARCHIVE_NAME
    with zipfile.ZipFile(archive_path, "x", compression=zipfile.ZIP_STORED) as archive:
        for name, (mode, content) in files.items():
            member = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = mode << 16
            archive.writestr(member, content)

    with zipfile.ZipFile(archive_path, "r") as archive:
        if archive.namelist() != list(files) or archive.testzip() is not None:
            raise ValueError("Archive inventory or integrity verification failed.")
        if extract is not None:
            extract.mkdir(parents=True, exist_ok=False)
        for member in archive.infolist():
            mode, expected = files[member.filename]
            content = archive.read(member)
            if content != expected or member.external_attr >> 16 != mode:
                raise ValueError(f"Archive member differs from Git: {member.filename}")
            if extract is not None:
                target = extract / member.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as file:
                    file.write(content)
                if target.read_bytes() != expected:
                    raise ValueError(f"Extracted member differs from Git: {member.filename}")
                if target.stat().st_mode & 0o777 != mode & 0o777:
                    target.chmod(mode & 0o777)

    with archive_path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    (output / "SHA256SUMS.txt").write_text(f"{digest}  {ARCHIVE_NAME}\n", encoding="ascii", newline="\n")
    inventory = {
        "source_commit": commit,
        "entries": [
            {"path": name, "mode": f"{mode:06o}", "bytes": len(content),
             "sha256": hashlib.sha256(content).hexdigest()}
            for name, (mode, content) in files.items()
        ],
    }
    (output / "SOURCE_MANIFEST.json").write_text(json.dumps(inventory, indent=2) + "\n", encoding="ascii", newline="\n")
    return {
        "source_commit": commit,
        "archive": ARCHIVE_NAME,
        "entries": len(files),
        "bytes": archive_path.stat().st_size,
        "sha256": digest,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True, help="full source commit SHA")
    parser.add_argument("--output", required=True, type=Path, help="new directory for the ZIP and SHA256SUMS.txt")
    parser.add_argument("--extract", type=Path, help="new directory for a verified clean extraction")
    args = parser.parse_args()
    try:
        evidence = package_source(args.commit, args.output, args.extract)
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Source packaging failed: {error}\n")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
