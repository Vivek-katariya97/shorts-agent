import pytest

from agent import config


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    for k, v in {"DATA": tmp_path, "VIDEOS": tmp_path / "videos", "REPORTS": tmp_path / "reports",
                 "DB_PATH": tmp_path / "agent.db", "SECRETS": tmp_path / "secrets", "ENV": tmp_path / ".env"}.items():
        monkeypatch.setattr(config, k, v)
