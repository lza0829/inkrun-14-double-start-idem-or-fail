import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture()
def client(tmp_path):
    from _harness import make_client

    return make_client(tmp_path)


@pytest.fixture()
def server(tmp_path):
    from _harness import boot_server

    base_url, shutdown = boot_server(tmp_path)
    try:
        yield base_url
    finally:
        shutdown()
