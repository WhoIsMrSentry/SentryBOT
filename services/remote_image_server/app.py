from __future__ import annotations

from remote_image.server import create_app, run_app


def get_app():
    return create_app()


app = create_app()


if __name__ == "__main__":
    run_app()
