"""App-owned singleton import with a durable destination intent and Beets job marker."""

import json
import os
import shutil
import sys
from contextlib import redirect_stdout
from pathlib import Path


def atomic(path, data):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w") as out:
        json.dump(data, out)
        out.flush()
        os.fsync(out.fileno())
    temporary.replace(path)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def run(request):
    from beets import config  # ty: ignore[unresolved-import] - Installed in the isolated acquisition runtime.
    from beets.library import Item, Library  # ty: ignore[unresolved-import] - Installed in the isolated acquisition runtime.
    from beets.util import syspath  # ty: ignore[unresolved-import] - Installed in the isolated acquisition runtime.
    from mediafile import MediaFile  # ty: ignore[unresolved-import] - Isolated runtime.

    if Path(request["config"]).is_file():
        config.set_file(request["config"])
    else:
        config["paths"]["singleton"] = "$artist - $title"
        config["paths"]["default"] = "$artist - $title"
    config["directory"] = request["library"]
    config["library"] = request["database"]
    # Use the library API, not autotagging/import plugins: saved recording and genre win.
    library = Path(request["library"]).resolve()
    source = Path(request["source"]).resolve()
    journal = Path(request["journal"])
    Path(request["database"]).parent.mkdir(parents=True, exist_ok=True)
    lib = Library(request["database"], directory=str(library))
    try:
        existing = list(lib.items(f"crate_digger_job:{request['job_id']}"))
        if len(existing) > 1:
            raise ValueError("Ambiguous import marker")
        item = existing[0] if existing else Item.from_path(str(source))
        item["crate_digger_job"] = request["job_id"]
        item["crate_digger_provider"] = request["external_id"]
        genre = request.get("genre")
        item.genres = [genre["label"]] if genre else []
        # Do not retain a provider genre-bearing comment.
        item.comments = f"{item.year} / {genre['label']}" if genre and item.year else ""
        if not existing:
            lib.add(item)
        if journal.exists():
            receipt = json.loads(journal.read_text())
            if receipt["job_id"] != request["job_id"]:
                raise ValueError("Wrong journal")
            destination = Path(receipt["path"])
        else:
            if existing and Path(syspath(item.path)).resolve().is_relative_to(library):
                raise ValueError(
                    "Import destination intent is missing; retain evidence for reconciliation"
                )
            destination = Path(syspath(item.destination()))
            if destination.exists():
                destination = destination.with_name(
                    f"{destination.stem} [{request['job_id']}]{destination.suffix}"
                )
            if destination.exists():
                raise ValueError("The collision-safe destination already exists")
            receipt = {"job_id": request["job_id"], "path": str(destination), "genre": genre}
            atomic(journal, receipt)
        destination = destination.resolve()
        if not destination.is_relative_to(library) or destination == library:
            raise ValueError("Destination outside library")
        # Marker and intended final path are committed before any file operation.
        item.path = os.fsencode(destination)
        item.store()
        receipt["genre"] = genre
        receipt["beets_item_id"] = item.id
        atomic(journal, receipt)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + "." + request["job_id"] + ".partial")
        # Recovery rewrites only this job's intended destination from its retained source.
        shutil.copyfile(source, temporary)
        with temporary.open("rb") as out:
            os.fsync(out.fileno())
        item.path = os.fsencode(temporary)
        item.write()
        os.replace(temporary, destination)
        item.path = os.fsencode(destination)
        item.store()
        saved = lib.get_item(item.id)
        if (
            saved is None
            or saved["crate_digger_job"] != request["job_id"]
            or Path(syspath(saved.path)) != destination
        ):
            raise ValueError("Import not committed")
        tags = MediaFile(str(destination))
        if (tags.genres or []) != ([genre["label"]] if genre else []) or (
            tags.comments or ""
        ) != item.comments:
            raise ValueError("Authoritative file tags were not written")
        receipt["committed"] = True
        atomic(journal, receipt)
        return receipt
    finally:
        lib._close()


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        with redirect_stdout(sys.stderr):
            result = run(request)
        print(json.dumps({"result": result}), flush=True)
    except Exception:
        print(
            json.dumps({"error": "Beets import needs attention; verified source retained."}),
            flush=True,
        )
        raise SystemExit(1) from None
