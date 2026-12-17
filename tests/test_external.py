import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import pytest

import config
from modules.browser import create_driver, close_driver
from modules.external import company_label, handoff, seen_jobs
from modules.naukri import Job, NaukriBot


def test_history():
    applied = [{"job_id": "1"}]
    failed = [{"job_id": "2", "note": "no Apply button found even after self-healing"},
              {"job_id": "3", "note": "wrong role"}]
    saved = [{"job_id": "4", "note": "https://www.naukri.com/job-listings-4"},
             {"job_id": "5", "note": "Opened for manual review at example.org"}]
    assert seen_jobs(applied, failed, saved, False) == {"1", "3", "5"}
    assert seen_jobs(applied, failed, saved, True) == {"1", "2", "3", "4", "5"}


def test_no_external_click():
    button = Mock()
    for skip, dry in [(True, False), (False, True)]:
        handoff(Mock(), button, dict(skip_external_apply=skip, dry_run=dry))
    button.click.assert_not_called()
    assert company_label("Apply on Company Website")
    assert not company_label("Apply")


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        target = "_blank" if "popup" in self.path else "_self"
        body = f"""<h1>Python Developer</h1><div class="job-desc">Python FastAPI</div>
        <a href="http://localhost:{self.server.server_port}/careers" target="{target}">
        <span>Apply on Company Website</span></a>"""
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body.encode())


def test_company_browser(tmp_path, monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cfg = config.load(str(tmp_path / "missing.json"))
    cfg["root"] = str(tmp_path)
    cfg["run"].update(headless=True, profile_dir=str(tmp_path / "prof"),
                      skip_external_apply=False, delay_between_actions=[0, 0])
    driver = create_driver(cfg, plain=True)
    cfg["run"]["headless"] = False  # Simulate the interactive terminal in headless CI.
    try:
        bot = NaukriBot(driver, cfg, Mock(enabled=False))
        results = driver.current_window_handle
        for mode, reply, expected in [("same", None, "external"), ("popup", "DONE", "applied")]:
            cfg["run"]["external_manual_prompt"] = reply is not None
            def review(prompt):
                assert reply is not None, "unattended mode must not prompt"
                assert driver.current_url.endswith("/careers")
                return reply
            monkeypatch.setattr("builtins.input", review)
            url = f"http://127.0.0.1:{server.server_port}/job-listings-{mode}-123456789"
            assert bot.process_job(Job("123456789", url, "Python Developer")) == expected
            if reply is None:
                assert "Needs review at localhost" in open(bot.external_csv, encoding="utf-8").read()
            assert driver.window_handles == [results]
            assert driver.current_window_handle == results
    finally:
        close_driver(driver)
        server.shutdown()
        server.server_close()


def test_covered_company_button(tmp_path, monkeypatch):
    from selenium.common.exceptions import ElementClickInterceptedException
    from selenium.webdriver.common.by import By
    from urllib.parse import quote

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cfg = config.load(str(tmp_path / "missing.json"))
    cfg["run"].update(headless=True, profile_dir=str(tmp_path / "profile"))
    driver = create_driver(cfg, plain=True)
    run = dict(skip_external_apply=False, headless=False, dry_run=False, external_manual_prompt=True)
    try:
        page = f"""<button id="company-site-button"
            onclick="location.href='http://localhost:{server.server_port}/careers'">
            Apply on company site</button>
            <header style="position:fixed;inset:0 0 auto;height:100px;background:white">Sticky header</header>"""
        driver.get("data:text/html," + quote(page))
        button = driver.find_element(By.ID, "company-site-button")
        with pytest.raises(ElementClickInterceptedException):
            button.click()
        def review(prompt):
            assert driver.current_url.endswith("/careers")
            return ""
        monkeypatch.setattr("builtins.input", review)
        status, note = handoff(driver, button, run)
        assert status == "external" and "Opened for manual review" in note, note

        driver.get("data:text/html," + quote(page))
        button = driver.find_element(By.ID, "company-site-button")
        driver.execute_script("""
            const old=arguments[0]; old.replaceWith(old.cloneNode(true));
            setTimeout(()=>document.querySelector('header').remove(), 500);
        """, button)
        status, note = handoff(driver, button, run)
        assert "Opened for manual review" in note, note

        driver.get("data:text/html," + quote(page + '<dialog open aria-modal="true">Sign in</dialog>'))
        button = driver.find_element(By.ID, "company-site-button")
        status, note = handoff(driver, button, run)
        assert status == "external" and "blocked" in note, note
        assert driver.current_url.startswith("data:")
    finally:
        close_driver(driver)
        server.shutdown()
        server.server_close()

def test_domain_review_does_not_prompt(monkeypatch):
    driver = Mock(current_window_handle="job", window_handles=["job"])
    driver.current_url = "https://www.naukri.com/job-listings-test-123456789"
    def navigate(d, button):
        d.current_url = "https://unverified.example/careers"
        return ""
    monkeypatch.setattr("modules.external.open_company", navigate)
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("unexpected prompt"))
    run = {"skip_external_apply": False, "dry_run": False}
    job = Job("123456789", "unused", "AI Engineer", "Evanti Tech")
    status, note = handoff(driver, Mock(), run, job, {"run":run}, Mock(enabled=True))
    assert status == "external" and "verify employer domain" in note
    rows = [{"job_id":job.id, "note":note}]
    assert job.id in seen_jobs([], [], rows, False)
    assert job.id not in seen_jobs([], [], rows, False, retry_manual=True)
