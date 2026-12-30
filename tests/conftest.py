import pytest

from nl2sql.data import build


@pytest.fixture(scope="session")
def db(tmp_path_factory):
    return build(tmp_path_factory.mktemp("db") / "ads.db")
