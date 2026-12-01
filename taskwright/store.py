"""Atomic writes for local case files."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .core import TaskError, json_bytes, slug


def write_bytes(path, contents, *, overwrite):
    path = Path(path)
    temporary_path = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(contents)
        if overwrite:
            os.replace(temporary_path, path)
        else:
            os.link(temporary_path, path)
    except FileExistsError as error:
        raise TaskError(f"{path} already exists.") from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def write_json(path, value, *, overwrite=False):
    write_bytes(path, json_bytes(value), overwrite=overwrite)


def case_path(root, case_id):
    if not slug(case_id):
        raise TaskError("Use a lowercase, hyphenated case ID.")
    return root / f"{case_id}.json"
