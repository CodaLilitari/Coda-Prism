"""Keep the user's recent files and update preferences outside UI tests."""

import pytest


@pytest.fixture(autouse=True)
def isolated_desktop_settings(request):
    if request.module.__name__.split(".")[-1] in ("test_gui", "test_workbenches"):
        monkeypatch = request.getfixturevalue("monkeypatch")
        tmp_path = request.getfixturevalue("tmp_path")
        monkeypatch.setenv("PRISM_PREFERENCES", str(tmp_path / "studio.ini"))
        monkeypatch.setenv("PRISM_UPDATE_HOME", str(tmp_path / "updates"))
        monkeypatch.setenv("PRISM_NO_UPDATE", "1")
