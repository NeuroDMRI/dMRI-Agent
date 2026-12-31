"""Local case index. No Qt, no scene access, and no user-controlled file paths."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from uuid import uuid4


def clean(value, limit=100, required=False):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid or overlong text")
    if required and not value.strip():
        raise ValueError("Enter a case name")
    return value.strip()


def _id(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("Invalid library identifier")
    return value


def _files(path):
    """Cover companion files as well (e.g. header + binary data, table schema)."""
    files = {}
    for file in sorted(path.rglob("*")):
        if file.is_symlink():
            raise ValueError("Linked files are not supported")
        if file.is_file():
            digest = sha256()
            with file.open("rb") as data:
                for block in iter(lambda: data.read(1024 * 1024), b""):
                    digest.update(block)
            files[file.relative_to(path).as_posix()] = digest.hexdigest()
    return files


class CaseStore:
    def __init__(self, root):
        self.root = Path(root)
        self.index = self.root / "library.sqlite3"

    @contextmanager
    def _connection(self, write=False):
        if self.root.is_symlink() or self.index.is_symlink():
            raise ValueError("Invalid library path")
        if write:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif not self.index.is_file():
            raise ValueError("Empty library")
        db = sqlite3.connect(str(self.index), timeout=4)
        db.row_factory = sqlite3.Row
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                    db.execute(
                        "CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, title TEXT, note TEXT)"
                    )
                    db.execute("""CREATE TABLE IF NOT EXISTS revisions (
                        id TEXT PRIMARY KEY, case_id TEXT, version INTEGER, created TEXT,
                        kind TEXT, data TEXT, UNIQUE(case_id,version))""")
                    db.execute("""CREATE TABLE IF NOT EXISTS previews (
                        revision TEXT, position INTEGER, png BLOB, PRIMARY KEY(revision, position))""")
                yield db
        finally:
            db.close()

    def history(self, case_id=None, query=""):
        needle = query.strip().casefold()
        if case_id is not None:
            _id(case_id)
        if not self.index.exists():
            return []
        with self._connection() as db:
            records = [
                dict(row)
                for row in db.execute(
                    """
                SELECT r.case_id,c.title,c.note,r.id AS revision,r.version,r.kind,r.created
                FROM revisions r JOIN cases c ON c.id=r.case_id
                WHERE (? IS NULL OR r.case_id=?) ORDER BY r.rowid DESC""",
                    (case_id, case_id),
                )
            ]

        if needle:
            return [
                row
                for row in records
                if any(needle in row[field].casefold() for field in ("title", "note", "case_id", "created"))
            ]
        return records

    def get(self, revision, db=None):
        if db is None:
            with self._connection() as conn:
                return self.get(revision, conn)
        row = db.execute(
            """SELECT r.case_id,c.title,c.note,r.id AS revision,r.version,
            r.kind,r.created,r.data FROM revisions r JOIN cases c ON c.id=r.case_id
            WHERE r.id=?""",
            (_id(revision),),
        ).fetchone()
        if not row:
            raise ValueError("Unknown saved revision")
        info = dict(row)
        data = json.loads(info.pop("data"))
        if data["schema"] != 1:
            raise ValueError("Unsupported archive version")
        # Only expose the local archive schema to callers. Preserve extension
        # metadata on disk when an existing library is explicitly selected.
        return dict(info, schema=1, items=data["items"], files=data["files"])

    def commit(self, title, note, case_id, kind, writer):
        """A failed writer never publishes a partial revision. Keep long I/O outside SQL locks."""
        if kind not in ("items", "selection", "scene"):
            raise ValueError("Invalid save mode")
        if case_id:
            if not self.history(case_id):
                raise ValueError("Unknown case")
            if title or note:
                raise ValueError("Edit the existing case separately")
        else:
            title, note = clean(title, required=True), clean(note, 500)
        if self.root.is_symlink():
            raise ValueError("Invalid library path")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        revision = uuid4().hex
        folder = self.root / revision
        staging = Path(tempfile.mkdtemp(prefix=".writing-", dir=self.root))
        moved = False
        try:
            items = writer(staging)
            files = _files(staging)
            if not files or (kind != "scene" and not items):
                raise ValueError("Nothing was written")
            if kind != "items" and set(files) != {"scene.mrb"}:
                raise ValueError("Expected one MRB per revision")
            previews = []
            for i, item in enumerate(items):
                png = item.pop("_preview", None)
                if png and len(png) < 200000:
                    previews.append((revision, i, png))
            data = json.dumps(dict(schema=1, items=items, files=files), ensure_ascii=False, allow_nan=False)
            with self._connection(write=True) as db:
                if not case_id:
                    case_id = uuid4().hex
                    db.execute("INSERT INTO cases VALUES(?,?,?)", (case_id, title, note))
                version = db.execute(
                    "SELECT count(*)+1 FROM revisions WHERE case_id=?", (case_id,)
                ).fetchone()[0]
                stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
                db.execute(
                    "INSERT INTO revisions VALUES(?,?,?,?,?,?)",
                    (revision, case_id, version, stamp, kind, data),
                )
                db.executemany("INSERT INTO previews VALUES(?,?,?)", previews)
                staging.rename(folder)
                moved = True
        except BaseException:
            shutil.rmtree(folder if moved else staging, ignore_errors=True)
            raise
        return self.get(revision)

    def preview(self, info, position):
        """Thumbnails live in the index. Old archives may store them next to data."""
        revision = _id(info["revision"])
        name = f"preview-{int(position)}.png"
        if name in info["files"]:
            path = self.root / revision / name
            if (
                not path.parent.is_symlink()
                and not path.is_symlink()
                and path.is_file()
                and path.stat().st_size < 200000
            ):
                return path.read_bytes()
            return None
        with self._connection() as db:
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='previews'"
            ).fetchone():
                return None
            row = db.execute(
                "SELECT png FROM previews WHERE revision=? AND position=?", (revision, position)
            ).fetchone()
            return row[0] if row else None

    def export_mrb(self, revision, destination):
        """Copy a verified archive to a user-chosen new file. Never overwrite another revision."""
        info = self.get(revision)
        if info["kind"] not in ("scene", "selection") or "scene.mrb" not in info["files"]:
            raise ValueError("This revision has no MRB")
        destination = Path(destination)
        if destination.suffix.lower() != ".mrb" or destination.resolve().is_relative_to(self.root.resolve()):
            raise ValueError("Choose a new MRB outside the library")
        source = self.verify(info) / "scene.mrb"
        with source.open("rb") as src:
            out = destination.open("xb")
            try:
                with out:
                    shutil.copyfileobj(src, out, length=1024 * 1024)
            except BaseException:
                destination.unlink(missing_ok=True)
                raise

    def edit(self, revision, title=None, note=None, labels=None):
        """Edit the case header or a revision's display labels. Never rewrite data files."""
        with self._connection(write=True) as db:
            info = self.get(revision, db)
            db.execute(
                "UPDATE cases SET title=?, note=? WHERE id=?",
                (
                    info["title"] if title is None else clean(title, required=True),
                    info["note"] if note is None else clean(note, 500),
                    info["case_id"],
                ),
            )
            if labels:
                entries = {r["id"]: r for r in info["items"]}
                for key, label in labels.items():
                    if key not in entries:
                        raise ValueError("Unknown item")
                    entries[key]["label"] = clean(label)
                data = json.loads(db.execute("SELECT data FROM revisions WHERE id=?", (revision,)).fetchone()[0])
                data["items"] = info["items"]
                db.execute("UPDATE revisions SET data=? WHERE id=?", (json.dumps(data), revision))
        return self.get(revision)

    def verify(self, info):
        folder = self.root / _id(info["revision"])
        if (
            self.root.is_symlink()
            or folder.is_symlink()
            or not folder.is_dir()
            or _files(folder) != info["files"]
        ):
            raise ValueError("Saved files missing or changed")
        for item in info["items"]:
            path = item.get("path")
            if path and path not in info["files"]:
                raise ValueError("Unknown saved file")
        return folder
