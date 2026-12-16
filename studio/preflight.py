"""Check the supported interpreter, installed packages, and Studio imports."""

import sys


def main():
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("Studio requires Python 3.12.x.")

    import fastapi
    import pydantic

    print(f"Python {sys.version.split()[0]}, FastAPI {fastapi.__version__}, Pydantic {pydantic.__version__}")

    from .api import app

    if not isinstance(app, fastapi.FastAPI):
        raise RuntimeError("Studio API import did not return a FastAPI application.")
    print("Studio API import OK")


if __name__ == "__main__":
    main()
