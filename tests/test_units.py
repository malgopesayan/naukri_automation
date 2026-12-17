import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from modules.ai import extract_json
from modules.answers import Answerer, match_option, pick_notice_option
from modules.naukri import build_search_url, min_required_experience
from modules.selfheal import trim_html
from modules.util import job_id_from_url


class NoAI: enabled = False


def A():
    cfg = config.load(os.devnull + ".missing")
    cfg["profile"].update(current_ctc_lpa=3.6, expected_ctc_lpa=7, total_experience_years=1.5,
                          current_city="Pune", skill_years={"python": 1.5})
    return Answerer(cfg, NoAI())


def test_extract_json():
    assert extract_json('<think>x</think>```json\n{"a": [1,2]}\n```') == {"a": [1, 2]}
    assert extract_json('Sure! {"index": 2} done') == {"index": 2}
    assert extract_json("nothing") is None


def test_rules():
    a = A()
    assert a.by_rules("What is your current CTC in lakhs?", None) == "3.6"
    assert a.by_rules("Expected CTC (INR)", None) == "700000"
    assert a.by_rules("Total years of experience", None) == "1.5"
    assert a.by_rules("Years of experience in Python", None) == "1.5"
    assert a.by_rules("Years of experience in Kubernetes", None) is None
    assert a.by_rules("Notice period?", ["Immediate", "15 Days or less", "1 Month", "2 Months"]) == "1 Month"
    assert a.by_rules("Are you willing to relocate?", ["Yes", "No"]) == "Yes"
    assert a.by_rules("Current location", ["Mumbai", "Pune"]) == "Pune"


def test_options():
    assert pick_notice_option(60, ["Immediate", "1 Month", "2 Months", "More than 3 Months"]) == 2
    assert match_option("yes", ["No", "Yes, I am"]) == 1


def test_url():
    cfg = config.load()
    u = build_search_url("Python Developer", "Pune", 2, cfg)
    assert u.startswith("https://www.naukri.com/python-developer-jobs-in-pune-2?k=Python+Developer&l=Pune")
    assert "experience=" in u and "jobAge=7" in u
    assert "wfhType=2" in build_search_url("AI Engineer", "Remote", 1, cfg)
    assert job_id_from_url("https://www.naukri.com/job-listings-python-dev-acme-pune-1-to-3-years-211125012345?src=x") == "211125012345"
    assert min_required_experience("3-5 Yrs") == 3 and min_required_experience("") is None


def test_trim():
    html = "<html><head><script>x</script></head><body><div class='a' style='x' onclick='bad()'><svg></svg><button id='b'>Go</button></div></body></html>"
    out = trim_html(html)
    assert "script" not in out and "svg" not in out and "onclick" not in out and "id=\"b\"" in out


def test_job_description_selector_can_self_heal():
    # An empty description skips the job, so a renamed block must be repairable.
    from modules.naukri import ELEMENTS
    assert not ELEMENTS["job_desc"].get("optional")


def test_stretch_years_allows_slightly_senior_jobs():
    from types import SimpleNamespace
    import config
    from modules.matching import mismatch
    cfg = config.load("missing.json")
    cfg["profile"]["total_experience_years"] = 1.5
    job = SimpleNamespace(title="AI ML Engineer", location="", experience="2-5 Yrs", description="")
    assert mismatch(job, cfg) is None
    cfg["search"]["stretch_years"] = 0
    assert "needs 2+ years" in mismatch(job, cfg)


def test_listing_experience_wins_over_description():
    import config
    from modules.matching import mismatch
    from modules.naukri import Job
    cfg = config.load("missing.json")
    cfg["profile"]["total_experience_years"] = 1.5
    job = Job(id="1", url="", title="AI Engineer", experience="1-3 Yrs",
              description="Python, FastAPI. 2+ years of experience preferred.")
    assert mismatch(job, cfg, detail=True) is None
    job.experience = ""
    job.description = "Python, FastAPI. 4+ years of experience."
    assert "requires 4+" in mismatch(job, cfg, detail=True)
    job.experience = "3-5 Yrs"
    assert "3-5 Yrs" in mismatch(job, cfg)
