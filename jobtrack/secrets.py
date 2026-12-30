"""Read runtime credentials from environment variables or mounted files."""

import os
from collections.abc import Mapping
from pathlib import Path


class SecretFileError(RuntimeError):
    """A configured credential file could not be read."""


def read_secret(name: str, environment: Mapping[str, str] = os.environ) -> str:
    file_variable = f"{name}_FILE"
    if file_variable in environment:
        path = environment[file_variable]
        try:
            if not path:
                raise ValueError("Empty file path")
            return Path(path).read_text(encoding="utf-8").rstrip("\r\n")
        except (OSError, ValueError):
            raise SecretFileError(f"Could not read the file configured by {file_variable}.") from None
    return environment.get(name, "")
