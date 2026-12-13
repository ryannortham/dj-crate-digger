"""Bind the image loaded for smoke to the OCI layout and its published digest."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path


def manifest(layout: Path) -> tuple[str, dict]:
    # Skopeo loads a single image. An index of images would make that choice ambiguous.
    (descriptor,) = json.loads((layout / "index.json").read_bytes())["manifests"]
    digest = descriptor["digest"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("Expected a SHA-256 OCI digest")
    data = (layout / "blobs" / "sha256" / digest[7:]).read_bytes()
    if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("OCI manifest checksum mismatch")
    return digest, json.loads(data)


def loaded_digest(layout: Path, config: str) -> str:
    digest, image = manifest(layout)
    if image["config"]["digest"] != config:
        raise ValueError("Docker loaded a different image configuration")
    print(f"Compressed layer bytes: {sum(layer['size'] for layer in image['layers'])}")
    print(f"Loaded OCI manifest: {digest}")
    return digest


def prepare(layout: Path, previous: Path) -> None:
    """ORAS skips blobs present at the destination. Always send the tested manifest and config."""
    _, image = manifest(layout)
    if not previous.is_file():
        print("No previous image available. Transferring the full layout.")
        return
    layers = json.loads(previous.read_bytes()).get("layers", [])
    published = {layer["digest"] for layer in layers}
    reused = 0
    for digest in {layer["digest"] for layer in image["layers"]} & published:
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
            raise ValueError("Expected a SHA-256 layer digest")
        blob = layout / "blobs" / "sha256" / digest[7:]
        reused += blob.stat().st_size
        blob.unlink()
    print(f"Layer bytes already published: {reused}")


def oras(*args: str) -> str:
    return subprocess.check_output(  # noqa: S603 - pinned ORAS binary and argument list
        [str(Path(os.environ["RUNNER_TEMP"]) / "oras"), *args], text=True
    ).strip()


def publish(layout: Path, tested: str, repository: str, sha: str, ref: str) -> str:
    digest, _ = manifest(layout)
    if digest != tested:
        raise ValueError("Transferred OCI image differs from the smoke-tested image")
    image = "ghcr.io/" + repository.lower()
    target = f"{image}:{sha}"
    oras("cp", "--concurrency", "8", "--from-oci-layout", f"{layout}@{digest}", target)
    if oras("resolve", target) != digest:
        raise ValueError("Published commit digest mismatch")
    if ref.startswith("refs/tags/v"):
        tag = ref.removeprefix("refs/tags/")
        oras("tag", f"{image}@{digest}", tag)
        if oras("resolve", f"{image}:{tag}") != digest:
            raise ValueError("Published version digest mismatch")
    print(f"Published {image}@{digest}")
    return f"{image}@{digest}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--loaded-config", help="configuration digest from docker image inspect")
    mode.add_argument("--prepare", type=Path, help="omit layers in the previous registry manifest")
    mode.add_argument("--tested-digest", help="publish only the manifest tested in the image job")
    args = parser.parse_args()
    if args.prepare is not None:
        prepare(args.layout, args.prepare)
        return
    if args.loaded_config is not None:
        output = "digest=" + loaded_digest(args.layout, args.loaded_config)
    else:
        output = "image=" + publish(
            args.layout,
            args.tested_digest,
            os.environ["GITHUB_REPOSITORY"],
            os.environ["GITHUB_SHA"],
            os.environ["GITHUB_REF"],
        )
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
        print(output, file=stream)


if __name__ == "__main__":
    main()
