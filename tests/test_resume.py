from unittest.mock import Mock

import pytest

import config
from modules import naukri, resume


@pytest.fixture
def setup_upload(tmp_path, monkeypatch):
    cfg = config.load(str(tmp_path / "missing.json"))
    cfg["root"] = str(tmp_path)
    cfg["profile"]["resume_path"] = "cv.pdf"
    (tmp_path / "cv.pdf").write_bytes(b"%PDF-test")
    driver = Mock(current_url=resume.PROFILE)
    field, body = Mock(), Mock(text="")
    driver.find_element.side_effect = lambda by, key: body if key == "body" else field
    field.send_keys.side_effect = lambda path: setattr(body, "text", "Resume uploaded successfully")
    wait = resume.WebDriverWait
    monkeypatch.setattr(resume, "WebDriverWait", lambda *a, **kw: wait(driver, 0))
    return cfg, driver, field, body


def test_upload(setup_upload, tmp_path):
    cfg, driver, field, _ = setup_upload
    assert resume.update_resume(driver, cfg)
    driver.get.assert_called_once_with(resume.PROFILE)
    field.send_keys.assert_called_once_with(str(tmp_path / "cv.pdf"))


@pytest.mark.parametrize("name", ["", "missing.pdf", "user_config.json"])
def test_invalid_path(setup_upload, name):
    cfg, driver, _, _ = setup_upload
    cfg["profile"]["resume_path"] = name
    assert not resume.update_resume(driver, cfg)
    driver.get.assert_not_called()


@pytest.mark.parametrize("settings", [{"dry_run": True}, {"update_resume_on_start": False}])
def test_skipped(setup_upload, settings):
    cfg, driver, _, _ = setup_upload
    cfg["run"].update(settings)
    assert not resume.update_resume(driver, cfg)
    driver.get.assert_not_called()


def test_redirect(setup_upload):
    cfg, driver, field, _ = setup_upload
    driver.current_url = "https://example.org/mnjuser/profile"
    assert not resume.update_resume(driver, cfg)
    field.send_keys.assert_not_called()


def test_stale_confirmation(setup_upload):
    cfg, driver, field, body = setup_upload
    body.text = "Resume uploaded successfully"
    assert not resume.update_resume(driver, cfg)
    field.send_keys.assert_called_once()


def test_once_after_login_before_search(setup_upload, monkeypatch):
    cfg, driver, _, _ = setup_upload
    cfg["search"].update(keywords=["Python"], locations=["Pune"], max_pages_per_search=1)
    bot = naukri.NaukriBot(driver, cfg, Mock(enabled=False))
    events = []
    monkeypatch.setattr(bot, "ensure_login", lambda: events.append("login"))
    monkeypatch.setattr(naukri, "update_resume", lambda *_: events.append("upload"))
    monkeypatch.setattr(bot, "collect_jobs", lambda *_: events.append("search") or [])
    bot.run_once()
    bot.run_once()
    assert events == ["login", "upload", "search", "login", "search"]
