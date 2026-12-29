"""python -m services.remote_server"""
from __future__ import annotations

import argparse
import logging
import secrets
import sys

import uvicorn

from . import settings as server_settings
from .app import create_app


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m services.remote_server", description=__doc__)
    parser.add_argument("--new-key", action="store_true", help="make a key for the .env files of this server and of the robot")
    if parser.parse_args().new_key:
        print(f"SENTRYBOT_SERVER_TOKEN={secrets.token_urlsafe(32)}")
        return 0
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = server_settings.load()
    problem = server_settings.why_unsafe(settings)
    if problem:
        print(f"not started: {problem}", file=sys.stderr)
        return 2
    uvicorn.run(create_app(settings), host=settings["host"], port=settings["port"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
