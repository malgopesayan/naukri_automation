from unittest.mock import Mock

import config
from modules.naukri import Job, NaukriBot
from modules.util import append_history, read_history


def make_bot(tmp_path, **settings):
    cfg = config.load(str(tmp_path / "missing.json"))
    cfg["root"] = str(tmp_path)
    cfg["run"].update(skip_external_apply=False, update_resume_on_start=False,
                      delay_between_jobs=[0, 0])
    cfg["search"].update(keywords=["AI ML Engineer"], locations=["India", "Remote", "Pune"],
                         randomize_order=False, max_pages_per_search=3)
    cfg["search"].update(settings)
    bot = NaukriBot(Mock(), cfg, Mock(enabled=False, calls=0))
    bot.ensure_login = Mock()
    return bot


def test_repeated_pages_and_fallback(tmp_path):
    bot = make_bot(tmp_path)
    searches = []
    def collect(kw, location, page):
        searches.append(kw)
        if kw == "Machine Learning Engineer":
            return [Job("888888", "example", "Machine Learning Engineer")]
        if kw != "AI ML Engineer":
            return []
        count = 16 if location == "Remote" else 20
        return [Job(str(i), "example", "Data Analyst") for i in range(count)]
    bot.collect_jobs = collect
    original = bot.process_job
    def process(job):
        if job.id == "888888":
            assert bot.stats["listings"] == 169
            assert bot.stats["duplicates"] == 148
            assert bot.stats["skipped"] == 20
            bot.stats["applied"] += 1
            return "applied"
        return original(job)
    bot.process_job = process
    bot.run_once()
    assert searches[:9] == ["AI ML Engineer"] * 9
    assert bot.stats["applied"] == 1
    assert len(bot.encountered) == 21
    assert "unique IDs: 21" in bot.summary()


def test_protect_submissions_and_recheck_previous_skips(tmp_path):
    base = tmp_path / "all excels"
    for file, jid, status, note in [
        ("applied", "1", "applied", ""),
        ("failed_or_skipped", "2", "skipped", "already applied"),
        ("failed_or_skipped", "3", "failed", "Apply clicked but no confirmation"),
        ("failed_or_skipped", "4", "skipped", "outside search locations"),
        ("external_links", "5", "external", "Needs review at example"),
        ("external_links", "6", "external", "Submission attempted but unconfirmed."),
        ("failed_or_skipped", "7", "failed", "no Apply button found even after self-healing"),
    ]:
        append_history(str(base / (file + ".csv")), dict(job_id=jid, status=status, note=note))
    (base / "external_attempts").mkdir()
    (base / "external_attempts" / "123456").touch()
    bot = make_bot(tmp_path)
    rows = [Job(j, "url", "AI Engineer") for j in ["1","2","3","4","5","6","7","123456","4"]]
    assert [j.id for j in bot._page_candidates(rows)] == ["4","7"]
    assert bot.stats["already_applied"] == 2
    assert bot.stats["external_history"] == 1
    assert bot.stats["failed_history"] == 1
    assert bot.stats["unconfirmed"] == 2
    assert bot.stats["duplicates"] == bot.stats["rechecked"] == 1
    assert bot.prefilter(rows[3]) is None
    bot._log(bot.failed_csv, rows[3], "skipped", "outside search locations")
    assert len(read_history(bot.failed_csv)) == 4


def test_no_expansion_when_disabled_or_matched(tmp_path):
    for enabled in [False, True]:
        bot = make_bot(tmp_path, expand_ai_search=enabled, locations=["Pune"], max_pages_per_search=1)
        bot.collect_jobs = Mock(return_value=[Job("123456", "url")])
        def process(job):
            if enabled:
                bot.stats["applied"] += 1
            return "skipped"
        bot.process_job = process
        bot.run_once()
        bot.collect_jobs.assert_called_once_with("AI ML Engineer", "Pune", 1)
