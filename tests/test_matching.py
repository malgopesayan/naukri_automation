from unittest.mock import Mock

import pytest

import config
from modules.answers import Answerer
from modules.matching import mismatch
from modules.naukri import Job, NaukriBot


@pytest.fixture
def cfg(tmp_path):
    c = config.load(str(tmp_path / "missing.json"))
    c["root"] = str(tmp_path)
    c["profile"].update(total_experience_years=1.5, skills=["Python", "FastAPI", "LangGraph"])
    c["search"]["locations"] = ["Pune"]
    return c


def listing(title="Python Developer", exp="1–3 years", desc="Python and FastAPI"):
    return Job("123456789", "https://www.naukri.com/job-listings-dev-123456789",
               title, "Example", exp, "Pune", desc)


@pytest.mark.parametrize("title", ["AI Engineer", "Junior ML Engineer", "GenAI Developer",
                                  "Python Backend Developer", "Machine Learning Engineer"])
def test_match(cfg, title):
    assert mismatch(listing(title), cfg, detail=True) is None


@pytest.mark.parametrize("job", [
    listing("Sales Engineer"), listing("Senior Python Engineer"), listing("Java Backend Engineer"),
    listing("AI Trainer"), listing("QA Automation Engineer Python"), listing("Python Support Engineer"),
    listing(exp="2–4 years"), listing(exp="2.5+ yrs"), listing(desc=""),
    listing(desc="Python FastAPI. Minimum 4 years required."), listing(desc="Python only"),
    listing(desc="Python FastAPI, 3+ years of experience"), listing("Backend Engineer", desc="Java Spring"),
])
def test_reject(cfg, job):
    assert mismatch(job, cfg, detail=True)


def test_location(cfg):
    job = listing()
    job.location = "Chennai"
    assert mismatch(job, cfg)


def test_detail_rechecked_before_apply(cfg, monkeypatch):
    job = listing()
    driver = Mock(current_url=job.url)
    driver.execute_script.return_value = ""
    bot = NaukriBot(driver, cfg, Mock(enabled=False))
    monkeypatch.setattr(bot, "_read_job_page", lambda j: setattr(j, "title", "Sales Manager"))
    assert bot._apply(job)[0] == "skipped"
    driver.find_elements.assert_not_called()


@pytest.mark.parametrize("city,preference,answer", [
    ("Pune", "No", "No"), ("Chennai", "No", "Yes"), ("Pune", "Yes", "Yes")
])
def test_relocation(cfg, city, preference, answer):
    cfg["profile"].update(current_city=city, willing_to_relocate=preference)
    q = "Are you currently residing in Chennai or willing to relocate to Chennai?"
    assert Answerer(cfg, Mock(enabled=False)).answer(q, ["Yes", "No", "Skip this question"]) == answer


def test_narrower_target(cfg):
    cfg["search"]["target_roles"] = ["AI Engineer"]
    assert mismatch(listing(), cfg)
    assert not mismatch(listing("Junior AI Engineer"), cfg)


def test_dry_run_preserves_history(cfg):
    cfg["run"]["dry_run"] = True
    bot = NaukriBot(Mock(), cfg, Mock(enabled=False))
    job = listing("Accountant")
    assert bot.process_job(job) == "skipped"
    assert job.id in bot.seen
    from pathlib import Path
    assert not Path(bot.failed_csv).exists()
