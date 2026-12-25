"""Language preference shared by the local UI and the Windows setup scripts."""
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel


class LanguagePreference(BaseModel):
    language: Literal["zh", "en"]


def read_language(directory: str) -> str:
    try:
        value = (Path(directory) / ".ui-language").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return ""
    return value if value in ("en", "zh") else ""


def write_language(directory: str, preference: LanguagePreference) -> None:
    """A partially written preference must never be read during startup."""
    with tempfile.NamedTemporaryFile(dir=directory, prefix=".locale-", delete=False) as tmp:
        tmp.write(preference.language.encode("ascii"))
    try:
        os.replace(tmp.name, Path(directory) / ".ui-language")
    finally:
        Path(tmp.name).unlink(missing_ok=True)
