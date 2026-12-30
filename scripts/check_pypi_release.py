"""Check one stable version on public PyPI without credentials or uploads."""

import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


def check_available(tag):
    if not re.fullmatch(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", tag):
        raise SystemExit("Expected a stable vMAJOR.MINOR.PATCH tag")
    version = tag[1:]
    url = f"https://pypi.org/pypi/ha-smoketest/{version}/json"
    try:
        with urlopen(url, timeout=30):
            raise SystemExit(f"ha-smoketest {version} already exists on PyPI")
    except HTTPError as exc:
        # A first publication has no project metadata yet. Only absence is OK.
        if exc.code != 404:
            raise SystemExit(f"PyPI lookup returned HTTP {exc.code}") from exc
    except (URLError, OSError) as exc:
        raise SystemExit("Cannot verify the version on PyPI") from exc
    print(f"PyPI does not list ha-smoketest {version}.")


if __name__ == "__main__":
    check_available(os.environ["TAG"])
