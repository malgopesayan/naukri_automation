from pathlib import Path
from urllib.parse import quote
from types import SimpleNamespace

import pytest

import config
from modules import company_form as cf
from modules.browser import create_driver, close_driver
from modules.naukri import Job


class AI:
    enabled = True

    def __init__(self):
        self.calls = 0

    def ask_json(self, user, **kw):
        self.calls += 1
        assert "<html>" in user and "secretToken" not in user and "person@example.com" not in user
        assert "<script>" not in user
        if "<field" not in user:
            return {"fields": {}, "action": 0}
        return {"fields": {"0":"full_name","1":"email","2":"current_city","3":"current_role",
                           "4":"resume_path","5":"phone","6":"phone"}, "action": 0}


FORM = """
<h1>Python Developer</h1>
<form method="post" onsubmit="event.preventDefault();document.title='sent';this.remove();document.body.innerHTML='Thank you for applying'">
<input type=hidden value="secretToken">
<label>Full name<input required></label>
<label>Email<input type=email required></label>
<label>City<select required><option value="">Select</option><option>Pune</option></select></label>
<label>Current role<input role=combobox onclick="menu1.hidden=false" readonly></label>
<div id=menu1 hidden><span role=option onclick="document.querySelector('[role=combobox]').value=this.innerText;menu1.hidden=true">Engineer</span></div>
<label>Resume<input type=file required></label>
<fieldset><legend>Office days</legend>
<label><input type=radio name=d required>Two</label><label><input type=radio name=d required>Three</label>
</fieldset>
<button type=submit>Submit application</button>
</form>
"""


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    root = tmp_path_factory.mktemp("chrome")
    cfg = config.load(str(root / "missing.json"))
    cfg["run"].update(headless=True, profile_dir=str(root / "profile"))
    driver = create_driver(cfg, plain=True)
    yield driver
    close_driver(driver)


@pytest.fixture
def scenario(browser, tmp_path, monkeypatch):
    cfg = config.load(str(tmp_path / "missing.json"))
    cfg["root"] = str(tmp_path)
    cfg["profile"].update(first_name="Test", last_name="Person", email="person@example.com",
                          current_city="Pune",current_role="Engineer",resume_path="cv.pdf",
                          external_answers={"Office days":"Three"})
    (tmp_path / "cv.pdf").write_bytes(b"%PDF-test")
    monkeypatch.setattr(cf,"verified_site",lambda *args: None)
    job = Job("123456789", "unused", "Python Developer", "Example")
    return browser, job, cfg, AI()


def load(driver, markup):
    driver.get("data:text/html;charset=utf-8," + quote(markup))


def test_form(scenario):
    driver, job, cfg, ai = scenario
    load(driver, FORM)
    assert cf.run_form(*scenario)[0] == "applied"
    assert driver.title == "sent"
    assert ai.calls == 1
    load(driver, FORM)
    assert cf.run_form(*scenario)[0] == "external"
    assert driver.title != "sent"


def test_review_before_submit(scenario):
    driver, job, cfg, ai = scenario
    cfg["run"]["external_auto_submit"] = False
    load(driver, FORM)
    assert cf.automate(*scenario)[0] == "review"
    assert driver.title != "sent"
    values = driver.execute_script("return [...document.forms[0].elements].map(e=>e.value)")
    assert values[1:5] == ["Test Person","person@example.com","Pune","Engineer"]
    assert values[5].endswith("cv.pdf")
    assert driver.execute_script("return document.querySelector('input:checked').parentElement.innerText") == "Three"


@pytest.mark.parametrize("markup", [
    FORM.replace("Python Developer", "Sales Manager"),
    FORM.replace("<button", "<input required placeholder='Passport'><button"),
    FORM.replace("Pune","Mumbai"),
    FORM.replace('method="post"', 'method="post" action="https://other.example/upload"'),
    FORM.replace("<button", "<input type=password><button"),
])
def test_refuse_ambiguous(scenario, markup):
    load(scenario[0], markup)
    assert cf.automate(*scenario)[0] == "review"
    assert scenario[0].title != "sent"


def test_domains():
    job = Job("123456789","unused","Python Developer","Navia Energy")
    assert cf.verified_site(SimpleNamespace(current_url="https://naviaenergy.com/jobs"), job, {"run":{}}) == "naviaenergy.com"
    with pytest.raises(cf.Review):
        cf.verified_site(SimpleNamespace(current_url="https://naviaenergy.com.example.org/"), job, {"run":{}})


def test_start_and_rescan(scenario):
    import json
    driver, job, cfg, ai = scenario
    load(driver, """<article><h2>Sales</h2><button>Apply</button></article>
    <article><h2>Python Developer</h2><button id="start">Apply now</button></article>
    <script>document.getElementById('start').onclick=()=>document.body.innerHTML=""" +
         json.dumps(FORM) + ";</script>")
    assert cf.run_form(*scenario)[0] == "applied"
    assert ai.calls == 2


def test_bad_model_mapping(scenario):
    driver, job, cfg, ai = scenario
    load(driver, FORM)
    ai.ask_json = lambda *args, **kwargs: {"fields":{"0":"phone"}, "action":0}
    assert cf.automate(*scenario)[0] == "review"
    assert driver.title != "sent"


def test_retry_previous_manual_only():
    from modules.external import seen_jobs
    rows = [{"job_id":"1", "note":"Opened for manual review at example.com"},
            {"job_id":"2", "note":"Submission attempted but unconfirmed."}]
    assert seen_jobs([], [], rows, False, retry_manual=True) == {"2"}


def test_missing_ai_and_ambiguous_submit(scenario):
    driver, job, cfg, ai = scenario
    load(driver, FORM.replace("</form>", "<button>Apply</button></form>"))
    assert cf.automate(*scenario)[0] == "review"
    assert driver.title != "sent"
    ai.enabled = False
    load(driver, FORM)
    assert cf.automate(*scenario)[0] == "review"
    assert driver.title != "sent"

def test_evanti_employer_only():
    cfg = {"run": {}}
    job = Job("123456789", "unused", "AI / ML Engineer", "Evanti Tech")
    site = SimpleNamespace(current_url="https://evanti.in/careers")
    assert cf.verified_site(site, job, cfg) == "evanti.in"
    job.company = "Another Tech"
    with pytest.raises(cf.Review):
        cf.verified_site(site, job, cfg)
    job.company = "Evanti Tech"
    site.current_url = "https://evanti.in.fake.example/applyNow"
    with pytest.raises(cf.Review):
        cf.verified_site(site, job, cfg)


def test_general_cv_form_not_submitted(tmp_path):
    driver = SimpleNamespace(current_url="https://evanti.in/applyNow",
                             execute_script=lambda script: {"blocked":False,"groups":[{}],"headings":[]})
    job = Job("123456789", "unused", "AI / ML Engineer", "Evanti Tech")
    status, reason = cf.automate(driver, job, {"root":str(tmp_path),"run":{},"profile":{}}, AI())
    assert status == "review" and "consent" in reason


@pytest.mark.parametrize("host", ["www.example.com", "other.example.com"])
def test_delayed_heading_and_blank_target(tmp_path, monkeypatch, host):
    from unittest.mock import Mock
    cfg = config.load(str(tmp_path / "missing.json"))
    cfg["root"] = str(tmp_path)
    job = Job("123456789", "unused", "AI Engineer", "Example")
    driver = Mock(current_url="https://www.example.com/jobs")
    link = Mock(tag_name="a", text="Apply")
    href = f"https://{host}/apply"
    link.get_attribute.side_effect = {"href": href, "target": "_blank"}.get
    link.get_dom_attribute.return_value = None
    driver.find_elements.return_value = [link]
    page = dict(groups=[], headings=[], blocked=False)
    driver.execute_script.side_effect = [page, dict(page, headings=[job.title]), False,
                                         dict(page, blocked=True)]
    monkeypatch.setattr(cf.time, "sleep", lambda _: None)
    monkeypatch.setattr(cf, "plan", lambda *args: ({}, {"el": link}))
    status, reason = cf.automate(driver, job, cfg, AI())
    assert status == "review"
    if host == "www.example.com":
        driver.get.assert_called_once_with(href)
        assert "CAPTCHA" in reason
    else:
        driver.get.assert_not_called()
        assert "new window" in reason
    link.click.assert_not_called()
