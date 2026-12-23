"""One-shot Compose helper. Uses only the Python standard library in the container."""
import hashlib
import os
from pathlib import Path
from secrets import token_hex
import shutil
import tempfile
from zipfile import ZipFile

DATA = Path("/data")
MANIFEST = Path(__file__).with_name("team.sha256")


def password(name, path):
    # Each credential gets a dedicated volume. Only the appropriate services mount it.
    supplied = os.environ.get(name)
    if path.exists():
        current = path.read_text()
        if not current or (supplied and supplied != current):
            raise SystemExit(f"{name} conflicts with the existing credentials. Keep the original .env.")
        return
    value = supplied or token_hex(24)
    if "\n" in value or "\r" in value:
        raise SystemExit(f"{name} must be a single line")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(value)
    tmp.chmod(0o444)
    tmp.replace(path)


def unpack(folder, manifest):
    candidates = sorted((folder / "team").glob("*.zip"))
    if not candidates:
        return  # Pre-extracted files, an existing DB or manual import.
    if len(candidates) != 1:
        raise SystemExit("Keep exactly one team ZIP in data/team/.")
    with ZipFile(candidates[0]) as archive, tempfile.TemporaryDirectory(dir=folder / "team") as tmp:
        staged = []
        for line in manifest.read_text().splitlines():
            expected, relative = line.split()
            target = folder / relative
            if target.exists():
                # The restore service will verify the existing files before using them.
                continue
            dest = Path(tmp) / target.name
            info = archive.getinfo("data/" + relative)
            if info.file_size > 2 * 1024**3:
                raise SystemExit(f"Unexpected file size for {relative}")
            with archive.open(info) as source, dest.open("wb") as out:
                shutil.copyfileobj(source, out, length=1024**2)
            with dest.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                    raise SystemExit(f"Wrong version or damaged ZIP: {relative}. Check the README.")
            staged.append((dest, target))
        for dest, target in staged:
            target.parent.mkdir(parents=True, exist_ok=True)
            # Staging is inside the same data mount, so publication is atomic per file.
            dest.replace(target)
            print("Prepared", target)


if __name__ == "__main__":
    password("POSTGRES_PASSWORD", Path("/auth/db/password"))
    password("APP_DB_PASSWORD", Path("/auth/api/app_db_password"))
    password("PGADMIN_DEFAULT_PASSWORD", Path("/auth/pgadmin/password"))
    if os.getenv("WEBGIS_DATA_MODE") != "manual":
        unpack(DATA, MANIFEST)
