"""Two folders, one workspace: the product (this repo) and the owner's own folder.

The product ships defaults (flows, agents, skills, assistants, templates, tools). The owner's folder holds what is
theirs (memory, projects, local settings) and may override any default by putting a file at the same path.
AICONSOLE_HOME points at the owner's folder; without it the two are the same folder, as they always were.
"""
import os
from pathlib import Path

PRODUCT = Path(__file__).resolve().parent.parent


def home():
    raw = os.environ.get("AICONSOLE_HOME")
    return Path(raw).expanduser().resolve() if raw else PRODUCT


def split(home_dir=None, product=None):
    """True when the owner's folder is not the product's folder."""
    return Path(home_dir or home()).resolve() != Path(product or PRODUCT).resolve()


def find(rel, home_dir=None, product=None):
    """The owner's file if there is one, else the product's default, else None. `rel` stays inside the folder."""
    parts = Path(rel).parts
    if not parts or Path(rel).is_absolute() or ".." in parts:
        return None
    for base in (Path(home_dir or home()), Path(product or PRODUCT)):
        p = base / rel
        if p.is_file() and not p.is_symlink():
            return p
    return None
