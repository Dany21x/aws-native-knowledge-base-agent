"""Synth-time Lambda bundle builder (no Docker).

Builds a deterministic staging directory that becomes the Lambda code asset for the
Query_Stack. The bundle must contain, at its root:

1. the ``src`` tree copied in as a TOP-LEVEL package (handlers are
   ``src.api.handler.handler`` / ``src.api.authorizer.handler``), respecting the
   asset-exclude intent (tests, .venv, cdk.out, infrastructure, docs, sample-docs,
   scripts, streamlit, __pycache__, .git, .pytest_cache); and
2. the pip-installed runtime third-party dependencies (``pydantic`` and its resolved
   deps ``pydantic-core`` + ``typing-extensions``) so ``import pydantic`` works.

pydantic v2 ships a COMPILED ``pydantic-core``, so this builder does a CROSS-PLATFORM
pip download targeting the Lambda runtime/architecture (linux manylinux x86_64,
CPython 3.13) rather than the local machine — no Docker required. tech.md: "Any
compiled dependency must be packaged for the Lambda runtime and architecture, not for
the local development machine."

boto3/botocore are provided by the python3.13 Lambda runtime and are NOT bundled;
aws-cdk-lib/constructs are synth-time only. Only the pin(s) in
``requirements-lambda.txt`` are installed.

The build is idempotent: the staging directory is cleaned and rebuilt on every synth
so repeated ``cdk synth`` / ``pytest`` runs are stable. A content hash of the inputs
(the ``src`` tree plus the requirements pin) lets the build skip the expensive pip
download when nothing changed, keeping the offline test fixture fast and deterministic.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys

# Lambda target: python3.13 / x86_64 (see rag_query_stack.py). These drive the
# cross-platform pip download so the LINUX manylinux wheel of pydantic-core is fetched
# instead of the local (Windows) build.
_PYTHON_VERSION = "3.13"
_IMPLEMENTATION = "cp"
_ABI = "cp313"
# manylinux2014 (glibc 2.17) is the broad-compatibility tag the Lambda runtime accepts.
_PLATFORMS = ["manylinux2014_x86_64"]

# Directories/paths under the repo root that the functions do not need. Mirrors the
# previous ``_ASSET_EXCLUDES`` intent for the copied source tree.
_SRC_EXCLUDES = {
    ".venv",
    "cdk.out",
    "__pycache__",
    "tests",
    ".git",
    "infrastructure",
    ".pytest_cache",
    "docs",
    "sample-docs",
    "scripts",
    "streamlit",
}


def _iter_source_files(src_root: str):
    """Yield (absolute_path, relative_path) for every file under ``src`` to bundle.

    Skips any ``__pycache__`` directories and excluded names anywhere in the tree.
    """
    for dirpath, dirnames, filenames in os.walk(src_root):
        # Prune excluded / pycache dirs in place so os.walk does not descend into them.
        dirnames[:] = [d for d in dirnames if d not in _SRC_EXCLUDES]
        for filename in filenames:
            if filename.endswith(".pyc"):
                continue
            abs_path = os.path.join(dirpath, filename)
            rel_path = os.path.relpath(abs_path, src_root)
            yield abs_path, rel_path


def _inputs_hash(src_root: str, requirements_path: str) -> str:
    """Deterministic hash over the src tree contents + the requirements pin.

    Used to skip the pip download + copy when nothing has changed since the last synth,
    so repeated synth/pytest runs stay fast without sacrificing correctness.
    """
    digest = hashlib.sha256()
    with open(requirements_path, "rb") as fh:
        digest.update(fh.read())
    for abs_path, rel_path in sorted(_iter_source_files(src_root), key=lambda p: p[1]):
        digest.update(rel_path.encode("utf-8"))
        with open(abs_path, "rb") as fh:
            digest.update(fh.read())
    return digest.hexdigest()


def _copy_src_tree(src_root: str, staging_dir: str) -> None:
    """Copy the ``src`` tree into ``<staging>/src`` (top-level ``src`` package)."""
    dest_src_root = os.path.join(staging_dir, "src")
    for abs_path, rel_path in _iter_source_files(src_root):
        dest = os.path.join(dest_src_root, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(abs_path, dest)


def _pip_install_linux_deps(requirements_path: str, staging_dir: str) -> None:
    """Cross-platform install of the pinned runtime deps into the staging root.

    Uses the interpreter running synth (``sys.executable -m pip``) so the correct pip
    (matching the active venv/Python 3.13) is used regardless of what a bare ``pip`` on
    PATH points at. ``--only-binary=:all:`` forces wheel-only resolution so the LINUX
    manylinux pydantic-core wheel is fetched rather than compiling locally.
    """
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "-r",
        requirements_path,
        "--target",
        staging_dir,
        "--no-cache-dir",
        "--only-binary=:all:",
        "--python-version",
        _PYTHON_VERSION,
        "--implementation",
        _IMPLEMENTATION,
        "--abi",
        _ABI,
    ]
    for platform in _PLATFORMS:
        cmd.extend(["--platform", platform])

    result = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "Lambda dependency install failed (cross-platform pip download). "
            f"Command: {' '.join(cmd)}\n\n{result.output}"
        )


def _prune_pycache(staging_dir: str) -> None:
    """Remove __pycache__ dirs from the finished bundle for a clean, stable asset."""
    for dirpath, dirnames, _ in os.walk(staging_dir):
        for d in list(dirnames):
            if d == "__pycache__":
                shutil.rmtree(os.path.join(dirpath, d), ignore_errors=True)
                dirnames.remove(d)


def build_lambda_bundle(repo_root: str, output_root: str, requirements_filename: str) -> str:
    """Build (or reuse) the Lambda bundle staging dir and return its path.

    ``repo_root``            repository root containing ``src`` and the requirements pin.
    ``output_root``          directory to place the staging dir under (e.g. ``cdk.out``).
    ``requirements_filename``the pinned runtime-deps file at the repo root.

    The staging directory is rebuilt only when the inputs (src tree + requirements)
    change; otherwise the existing bundle is reused so repeated synths are fast and
    deterministic. Returns the absolute path to pass to ``lambda_.Code.from_asset``.
    """
    src_root = os.path.join(repo_root, "src")
    requirements_path = os.path.join(repo_root, requirements_filename)

    staging_dir = os.path.join(output_root, "lambda-bundle")
    stamp_path = os.path.join(output_root, "lambda-bundle.hash")

    current_hash = _inputs_hash(src_root, requirements_path)

    # Reuse an existing bundle when the inputs are unchanged and the bundle looks intact.
    if os.path.isdir(staging_dir) and os.path.isfile(stamp_path):
        try:
            with open(stamp_path, "r", encoding="utf-8") as fh:
                previous_hash = fh.read().strip()
        except OSError:
            previous_hash = ""
        if previous_hash == current_hash and os.path.isdir(os.path.join(staging_dir, "src")):
            return staging_dir

    # Clean rebuild for a deterministic, idempotent asset.
    if os.path.exists(staging_dir):
        shutil.rmtree(staging_dir, ignore_errors=True)
    os.makedirs(staging_dir, exist_ok=True)

    _pip_install_linux_deps(requirements_path, staging_dir)
    _copy_src_tree(src_root, staging_dir)
    _prune_pycache(staging_dir)

    os.makedirs(output_root, exist_ok=True)
    with open(stamp_path, "w", encoding="utf-8") as fh:
        fh.write(current_hash)

    return staging_dir
