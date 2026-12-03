#!/usr/bin/env python3
"""
Create or update an App Platform app from its spec in .do/, filling in the secrets (docs/deployment.md §3.3, §9).

    tools/do/apply_spec.py .do/staging.yaml                 # secrets from ~/.config/bbms-do/staging.env
    tools/do/apply_spec.py .do/staging.yaml --env-file F    # or from F

The spec in the repo holds no secrets: each `<secret:NAME>` is replaced with NAME's value from the env file (lines of
NAME=value, kept outside the repo and readable only by you). The filled-in spec is written to a private temporary
file next to the env file, given to `doctl apps create --upsert`, then deleted; no secret is printed.

Needs doctl, logged in to the right DigitalOcean account (`doctl auth init`). Python's standard library only.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

CONFIG = Path.home() / ".config" / "bbms-do"
PLACEHOLDER = re.compile(r"<secret:([A-Z0-9_]+)>")


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name, _, value = line.partition("=")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]  # NAME="a value", as .env files are often written
            values[name.strip()] = value
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("spec", type=Path, help="The app spec, e.g. .do/staging.yaml")
    parser.add_argument("--env-file", type=Path, help="Secrets (default: ~/.config/bbms-do/<spec name>.env)")
    parser.add_argument("--wait", action="store_true", help="Wait for the deploy to finish")
    args = parser.parse_args()

    env_file = args.env_file or CONFIG / f"{args.spec.stem}.env"
    if not env_file.exists():
        print(f"No secrets file at {env_file}", file=sys.stderr)
        return 1
    if env_file.stat().st_mode & 0o077:
        print(f"{env_file} can be read by others: chmod 600 it first", file=sys.stderr)
        return 1
    secrets = read_env(env_file)
    spec = args.spec.read_text()
    missing = sorted({name for name in PLACEHOLDER.findall(spec) if not secrets.get(name)})
    if missing:
        print(f"Missing from {env_file}: {', '.join(missing)}", file=sys.stderr)
        return 1
    # Each placeholder sits inside "double quotes" in the YAML: escape what would end or change the string there.
    filled = PLACEHOLDER.sub(lambda m: secrets[m.group(1)].replace("\\", "\\\\").replace('"', '\\"'), spec)

    fd, path = tempfile.mkstemp(prefix="spec-", suffix=".yaml", dir=env_file.parent)  # mode 600
    try:
        with os.fdopen(fd, "w") as out:
            out.write(filled)
        command = ["doctl", "apps", "create", "--upsert", "--spec", path, "--format", "ID,DefaultIngress,Updated"]
        if args.wait:
            command.append("--wait")
        return subprocess.run(command).returncode
    finally:
        os.unlink(path)


if __name__ == "__main__":
    sys.exit(main())
