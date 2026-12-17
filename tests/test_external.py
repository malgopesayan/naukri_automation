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
        for mode, reply, expected in [("same", "", "external"), ("popup", "DONE", "applied")]:
            def review(prompt):
                assert driver.current_url.endswith("/careers")
                return reply
            monkeypatch.setattr("builtins.input", review)
            url = f"http://127.0.0.1:{server.server_port}/job-listings-{mode}-123456789"
            assert bot.process_job(Job("123456789", url, "Python Developer")) == expected
            assert driver.window_handles == [results]
            assert driver.current_window_handle == results
    finally:
        close_driver(driver)
        server.shutdown()
        server.server_close()
