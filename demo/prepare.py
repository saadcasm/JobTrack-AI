"""Generate local credentials and Compose-ready copies of the n8n workflows."""

import argparse
import json
import os
import stat
from pathlib import Path
from secrets import token_urlsafe


ROOT = Path(__file__).resolve().parents[1]
SECRET_NAMES = ("api_key", "automation_key", "webhook_key", "n8n_encryption_key", "postgres_password")
NATIVE_API = "http://127.0.0.1:8000/"
COMPOSE_API = "http://backend:8000/"


def prepare_secrets(directory: Path) -> None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix" and (directory.is_symlink() or stat.S_IMODE(directory.stat().st_mode) & 0o077):
        raise SystemExit(f"Use a private, non-symlink secrets directory (chmod 700). Check {directory}.")

    for name in SECRET_NAMES:
        path = directory / name
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o444)
        except FileExistsError:
            if path.is_symlink() or not path.is_file() or not path.stat().st_size:
                raise SystemExit(f"Check the existing secret file at {path}.")
            continue
        with os.fdopen(descriptor, "w", encoding="utf-8") as secret:
            if os.name == "posix":
                # Compose mounts the file with its host permissions. The parent stays private.
                os.fchmod(secret.fileno(), 0o444)
            secret.write(token_urlsafe(32))


def prepare_workflows(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for path in sorted(source.glob("*.json")):
        workflow = json.loads(path.read_text(encoding="utf-8"))
        for node in workflow["nodes"]:
            if node["type"] == "n8n-nodes-base.httpRequest":
                url = node["parameters"]["url"]
                if not url.startswith(NATIVE_API):
                    raise ValueError(f"Unexpected API URL in {path.name}.")
                node["parameters"]["url"] = COMPOSE_API + url.removeprefix(NATIVE_API)
        (destination / path.name).write_text(json.dumps(workflow, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secrets-dir", type=Path, default=ROOT / ".secrets")
    parser.add_argument("--workflows-dir", type=Path, default=ROOT / ".demo-workflows")
    args = parser.parse_args()
    prepare_secrets(args.secrets_dir)
    prepare_workflows(ROOT / "n8n" / "workflows", args.workflows_dir)
    print(f"Credentials are ready in {args.secrets_dir}.")
    print(f"Importable workflows are ready in {args.workflows_dir}.")


if __name__ == "__main__":
    main()
