import pytest


@pytest.fixture(autouse=True)
def own_projects_folder(monkeypatch, tmp_path):
    """Tests never see the projects in the user's real Documents/Panel Tracker folder."""
    from panel_tracker import server

    monkeypatch.setattr(server, "MY_DIR", tmp_path / "my projects")
