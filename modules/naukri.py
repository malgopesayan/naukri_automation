"""The Naukri.com flow: login -> search -> read cards -> open job -> Apply -> answer chatbot questions -> log."""
import random
from pathlib import Path
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlencode

from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from modules.answers import Answerer
from modules.external import company_label, handoff, history_reasons
from modules.matching import mismatch, min_required_experience
from modules.panel import snapshot, respond
from modules.resume import update_resume
from modules.browser import go, human_click, human_scroll, human_type, page_text
from modules.selfheal import Healer
from modules.util import (append_history, applied_today, human_sleep, job_id_from_url, logger, read_history,
                          slugify)

HOME = "https://www.naukri.com/"
LOGIN_URL = "https://www.naukri.com/nlogin/login"

# Every element the bot needs. First selector that matches wins; learned (healed) selectors go first.
# optional=True -> absence is normal (e.g. no chatbot), so the AI is NOT asked to repair it.
ELEMENTS = {
    "login_username": {"desc": "email / username input on the Naukri login form",
                       "selectors": ["#usernameField", "input[placeholder*='Email' i]", "input[type='text'][name*='user' i]"]},
    "login_password": {"desc": "password input on the Naukri login form",
                       "selectors": ["#passwordField", "input[type='password']"]},
    "login_submit": {"desc": "Login submit button on the login form",
                     "selectors": ["button[type='submit']", "button.loginButton", "button[class*='login' i]"]},
    "logged_in_marker": {"desc": "something only shown when logged in (profile avatar / drawer)", "optional": True,
                         "selectors": ["div.nI-gNb-drawer__icon", "div.nI-gNb-drawer", "a[href*='/mnjuser/profile']",
                                       "img[alt*='profile' i]", "[class*='nI-gNb-drawer']"]},
    "login_button_header": {"desc": "Login button in the header (only when logged out)", "optional": True,
                            "selectors": ["#login_Layer", "a[title='Jobseeker Login']", "a[href*='nlogin/login']"]},
    "job_card": {"desc": "one job result card in the search results list",
                 "selectors": ["div.srp-jobtuple-wrapper", "div.cust-job-tuple", "article.jobTuple", "div[class*='jobTuple']"]},
    "card_title": {"desc": "job title link inside a job result card (href = job page)",
                   "selectors": ["a.title", "a[class*='title']", "a[href*='job-listings']"]},
    "card_company": {"desc": "company name inside a job result card", "optional": True,
                     "selectors": ["a.comp-name", "a[class*='comp-name']", "span[class*='comp-name']", "[class*='subTitle']"]},
    "card_exp": {"desc": "experience required (e.g. '1-3 Yrs') inside a job result card", "optional": True,
                 "selectors": ["span.expwdth", "span[class*='expwdth']", "span[class*='exp']"]},
    "card_loc": {"desc": "job location inside a job result card", "optional": True,
                 "selectors": ["span.locWdth", "span[class*='locWdth']", "span[class*='loc']"]},
    "job_title": {"desc": "job title heading on the job detail page",
                  "selectors": ["h1[class*='jd-header-title']", "h1.jd-header-title", "h1"]},
    "job_company": {"desc": "company name on the job detail page", "optional": True,
                    "selectors": ["div[class*='jd-header-comp-name'] a", "a[class*='comp-name']", "[class*='jd-header-comp-name']"]},
    "job_desc": {"desc": "job description text block on the job detail page",
                 "selectors": ["div[class*='JDC__dang-inner-html']", "section[class*='job-desc-container']",
                               "div.job-desc", "div[class*='dang-inner-html']", "section[class*='job-desc']"]},
    "apply_button": {"desc": "the main blue 'Apply' button on the job detail page (NOT 'Apply on company site')",
                     "selectors": ["button#apply-button", "button.apply-button", "button[class*='apply-button']", "button[id*='apply' i]"]},
    "external_button": {"desc": "'Apply on company site' button", "optional": True,
                        "selectors": ["#company-site-button", "button[class*='company-site']", "a[class*='company-site']",
                                      "xpath://*[self::button or self::a or @role='button'][contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'apply on company')]"]},
    "already_applied": {"desc": "'Applied' marker shown when you already applied", "optional": True,
                        "selectors": ["#already-applied", "[class*='already-applied']"]},

}

SUCCESS_RE = re.compile(r"successfully applied|application (has been )?(sent|submitted)|you have applied|applied to .{0,80}successfully", re.I)
CLOSED_RE = re.compile(r"no longer (accepting|available)|job (has )?(been )?(expired|closed)|this job is closed|position has been filled", re.I)
LIMIT_RE = re.compile(r"(daily|day)\s+(apply\s+)?limit|reached (the |your )?(daily|maximum|max)|too many (applications|requests)", re.I)


class NeedLogin(Exception):
    pass


class DailyLimit(Exception):
    pass


@dataclass
class Job:
    id: str
    url: str
    title: str = ""
    company: str = ""
    experience: str = ""
    location: str = ""
    description: str = ""
    note: str = ""


def build_search_url(keyword: str, location: str, page: int, cfg: dict) -> str:
    s = cfg["search"]
    loc = (location or "").strip()
    remote = loc.lower() in ("remote", "work from home", "wfh")
    path = f"{slugify(keyword)}-jobs"
    if loc and not remote:
        path += f"-in-{slugify(loc)}"
    if page > 1:
        path += f"-{page}"
    q = [("k", keyword)]
    if loc and not remote:
        q.append(("l", loc))
    if s.get("experience") not in (None, ""):
        q.append(("experience", int(s["experience"])))
    if s.get("job_age_days"):
        q.append(("jobAge", int(s["job_age_days"])))
    modes = [m.lower() for m in s.get("work_mode", [])] + (["remote"] if remote else [])
    code = {"office": 0, "remote": 2, "hybrid": 3}
    for m in dict.fromkeys(modes):
        if m in code:
            q.append(("wfhType", code[m]))
    return f"{HOME}{path}?{urlencode(q)}"


class NaukriBot:
    def __init__(self, driver, cfg: dict, ai):
        self.d = driver
        self.cfg = cfg
        self.run_cfg = cfg["run"]
        self.answerer = Answerer(cfg, ai)
        self.h = Healer(driver, cfg, ai, ELEMENTS, profile_brief=self.answerer.brief())
        self.applied_csv = f"{cfg['root']}/all excels/applied.csv"
        self.failed_csv = f"{cfg['root']}/all excels/failed_or_skipped.csv"
        self.external_csv = f"{cfg['root']}/all excels/external_links.csv"
        failed = read_history(self.failed_csv)
        self.previous_skips = {r["job_id"]: r.get("note") for r in failed if r.get("status") == "skipped"}
        self.history = history_reasons(read_history(self.applied_csv), failed,
                                       read_history(self.external_csv), self.run_cfg["skip_external_apply"],
                                       self.run_cfg.get("retry_manual_external", False))
        attempts = Path(cfg["root"]) / "all excels" / "external_attempts"
        if attempts.is_dir():
            for marker in attempts.iterdir():
                if marker.name.isdigit():
                    self.history.setdefault(marker.name, "unconfirmed")
        self.seen = set(self.history)
        self.encountered = set()
        logger.info("Company applications: %s", "save links only" if self.run_cfg["skip_external_apply"]
                    else "dry run" if self.run_cfg["dry_run"] else "NVIDIA form analysis" if ai.enabled else "NVIDIA disabled (review required)")
        logger.info("External review: %s", "interactive" if self.run_cfg.get("external_manual_prompt") is True
                    else "log and continue")
        if self.run_cfg["dry_run"]:
            self.seen.clear()
        self._resume_checked = False
        self.stats = Counter()
        self.since_break = 0
        self.break_after = self._next_break()
        self.unanswered: list[str] = []

    # ================================================================== login
    def logged_in(self) -> bool:
        try:
            if any(c.get("name") == "nauk_at" for c in self.d.get_cookies()):
                return True
        except WebDriverException:
            pass
        if self.h.find("login_button_header", timeout=1, heal=False):
            return False
        return bool(self.h.find("logged_in_marker", timeout=2, heal=False))

    def ensure_login(self) -> None:
        go(self.d, HOME, self.cfg)
        if self.logged_in():
            logger.info("Logged in to Naukri.")
            return
        acc = self.cfg["account"]
        if not acc.get("manual_login") and acc.get("username") and acc.get("password"):
            self._auto_login(acc)
            if self.logged_in():
                return
            logger.info("Automatic login did not finish (captcha / OTP?). Please complete it in the Chrome window.")
        else:
            go(self.d, LOGIN_URL, self.cfg)
            logger.info(">>> Please log in to Naukri in the Chrome window (one time only). Waiting up to %ss...",
                        self.run_cfg["login_wait_seconds"])
        end = time.time() + self.run_cfg["login_wait_seconds"]
        while time.time() < end:
            time.sleep(3)
            if self.logged_in():
                logger.info("Login detected.")
                time.sleep(2)
                return
        raise NeedLogin("not logged in to Naukri - login was not completed in time")

    def _auto_login(self, acc: dict) -> None:
        go(self.d, LOGIN_URL, self.cfg)
        u = self.h.find("login_username", timeout=8)
        p = self.h.find("login_password", timeout=3)
        if not (u and p):
            return
        human_click(self.d, u); human_type(u, acc["username"])
        human_sleep(self.run_cfg["delay_between_actions"])
        human_click(self.d, p); human_type(p, acc["password"])
        human_sleep(self.run_cfg["delay_between_actions"])
        btn = self.h.find("login_submit", timeout=3)
        if btn:
            human_click(self.d, btn)
        else:
            p.send_keys(Keys.ENTER)
        time.sleep(5)

    # ================================================================== search + cards
    def collect_jobs(self, keyword: str, location: str, page: int) -> list[Job]:
        url = build_search_url(keyword, location, page, self.cfg)
        logger.info("Search: %r in %r page %d", keyword, location, page)
        go(self.d, url, self.cfg)
        human_scroll(self.d)
        cards = self.h.find_all("job_card", timeout=8)
        jobs: list[Job] = []
        for c in cards:
            try:
                t = self.h.find("card_title", root=c, timeout=1)
                if not t:
                    continue
                href = (t.get_attribute("href") or "").split("#")[0]
                if not href:
                    continue
                def txt(name):
                    e = self.h.find(name, root=c, timeout=0.3, heal=False)
                    return e.text.strip() if e else ""
                jobs.append(Job(id=job_id_from_url(href), url=href, title=(t.get_attribute("title") or t.text).strip(),
                                company=txt("card_company"), experience=txt("card_exp"), location=txt("card_loc")))
            except WebDriverException:
                continue
        logger.info("  found %d jobs on this page", len(jobs))
        return jobs

    def prefilter(self, job: Job) -> str | None:
        """Cheap checks using only what the card shows. Returns a skip reason or None."""
        s = self.cfg["search"]
        t, c = job.title.lower(), job.company.lower()
        for w in s["skip_title_words"]:
            if re.search(rf"(?<![a-z0-9]){re.escape(w.lower())}(?![a-z0-9])", t):
                return f"title has '{w}'"
        for w in s["skip_company_words"]:
            if w.lower() in c:
                return f"company has '{w}'"
        return mismatch(job, self.cfg)

    # ================================================================== one job
    def process_job(self, job: Job) -> str:
        reason = self.prefilter(job)
        if reason:
            self.stats["skipped"] += 1
            logger.info("- skip: %s @ %s (%s)", job.title, job.company, reason)
            self._log(self.failed_csv, job, "skipped", reason)
            return "skipped"
        logger.info("* %s @ %s [%s] %s", job.title, job.company, job.experience, job.location)
        list_handle = self.d.current_window_handle
        dedicated = not self.run_cfg["skip_external_apply"] and not self.run_cfg["dry_run"]
        if dedicated:
            # Keep the search results intact even when the company replaces the job page.
            self.d.switch_to.new_window("tab")
            opened_tab = True
        else:
            opened_tab = self._open_job_tab(job, list_handle)
        try:
            if dedicated:
                self.d.get(job.url)
            status, note = self._apply(job)
        except NeedLogin:
            raise
        except DailyLimit:
            self._log(self.failed_csv, job, "failed", "daily limit reached")
            raise
        except Exception as e:
            self.h.snapshot(f"error_{job.id}")
            status, note = "failed", f"{type(e).__name__}: {str(e)[:160]}"
        finally:
            self._back_to_list(list_handle, opened_tab)
        self.stats[status] += 1
        if status == "applied":
            self._log(self.applied_csv, job, "applied", note)
            logger.info("  APPLIED  ✓")
        elif status == "external":
            self._log(self.external_csv, job, "external", note)
            logger.info("  External: %s", note)
        elif status == "dry_run":
            self.seen.add(job.id)
            logger.info("  [dry run] %s", note or "would apply")
        else:
            self._log(self.failed_csv, job, status, note)
            logger.info("  %s: %s", status, note)
        return status

    def _open_job_tab(self, job: Job, list_handle: str) -> bool:
        """Click the card like a person would (opens a new tab); fall back to a direct visit."""
        before = set(self.d.window_handles)
        link = None
        try:
            for a in self.d.find_elements(By.CSS_SELECTOR, "a[href*='job-listings']"):
                if job.id and job.id in (a.get_attribute("href") or "") and a.is_displayed():
                    link = a
                    break
        except WebDriverException:
            pass
        if link is not None:
            human_click(self.d, link)
            time.sleep(random.uniform(1.5, 2.5))
            new = [h for h in self.d.window_handles if h not in before]
            if new:
                self.d.switch_to.window(new[0])
                return True
            if self.d.current_url.rstrip("/") != self.d.current_url:   # navigated in same tab
                pass
            if job.id in self.d.current_url:
                return False
        self.d.get(job.url)
        time.sleep(random.uniform(1.5, 2.5))
        return False

    def _back_to_list(self, list_handle: str, opened_tab: bool) -> None:
        try:
            if opened_tab:
                if self.d.current_window_handle != list_handle:
                    self.d.close()
                self.d.switch_to.window(list_handle)
            elif job_id_from_url(self.d.current_url) != "" and "job-listings" in self.d.current_url:
                self.d.back()
                time.sleep(1.5)
        except WebDriverException:
            handles = self.d.window_handles
            if handles:
                self.d.switch_to.window(list_handle if list_handle in handles else handles[0])

    def _read_job_page(self, job: Job) -> None:
        human_sleep(self.run_cfg["delay_between_actions"])
        human_scroll(self.d, 2)
        t = self.h.find("job_title", timeout=6, heal=False)
        job.title = t.text.strip() if t else ""
        exp = self.d.find_elements(By.CSS_SELECTOR, "[class*='jd-header-exp'], [class*='exp-wrap']")
        if exp and exp[0].is_displayed():
            job.experience = exp[0].text.strip() or job.experience
        c = self.h.find("job_company", timeout=1, heal=False)
        if c:
            job.company = c.text.strip()
        desc = self.h.find("job_desc", timeout=3)
        # Skills are often listed outside the description block (Key Skills chips, collapsed text).
        parts = [desc] if desc else []
        parts += self.d.find_elements(By.CSS_SELECTOR, "section[class*='job-desc-container'], [class*='key-skill' i], [class*='keySkill' i], [data-testid='key-skills']")
        texts = []
        for el in parts:
            text = (el.get_attribute("innerText") or "").strip()
            if text and text not in texts:
                texts.append(text)
        job.description = "\n".join(texts)
        logger.info("  read %d characters of job details", len(job.description))

    def _apply(self, job: Job) -> tuple[str, str]:
        if "login" in self.d.current_url and "nlogin" in self.d.current_url:
            raise NeedLogin("redirected to login")
        text = page_text(self.d)
        if CLOSED_RE.search(text[:3000]):
            return "failed", "job closed / expired"
        if job_id_from_url(self.d.current_url) != job.id:
            return "skipped", "job link redirected to a different listing"
        self._read_job_page(job)
        reason = self.prefilter(job) or mismatch(job, self.cfg, detail=True)
        if reason:
            return "skipped", reason
        s = self.cfg["search"]
        low = job.description.lower()
        for w in s["skip_description_words"]:
            if w.lower() in low:
                return "skipped", f"description has '{w}'"
        for w in s["skip_company_words"]:
            if w.lower() in job.company.lower():
                return "skipped", f"company has '{w}'"

        if self.h.find("already_applied", timeout=1, heal=False):
            return "skipped", "already applied"
        ext = self.h.find("external_button", timeout=1, heal=False)
        if ext is not None:
            return handoff(self.d, ext, self.run_cfg, job, self.cfg, self.answerer.ai)
        btn = self.h.find("apply_button", timeout=4, heal=False)
        if btn is None and ext is None:
            if CLOSED_RE.search(page_text(self.d)):
                return "failed", "job closed / expired"
            btn = self.h.find("apply_button", timeout=1, heal=True)      # layout changed? -> self-heal
        label = (btn.text if btn else "").strip().lower()
        if btn is not None and "applied" in label and "apply" not in label.replace("applied", ""):
            return "skipped", "already applied"
        if btn is not None and company_label(label):
            return handoff(self.d, btn, self.run_cfg, job, self.cfg, self.answerer.ai)
        if btn is None:
            return "failed", "no Apply button found even after self-healing"
        if self.run_cfg["dry_run"]:
            return "dry_run", ""
        human_sleep(self.run_cfg["delay_between_actions"])
        if not human_click(self.d, btn):
            return "failed", "could not click Apply"
        return self._after_apply_click(job)

    # ================================================================== after clicking Apply
    def _state(self, job=None) -> str:
        if "nlogin" in self.d.current_url:
            return "login"
        text = page_text(self.d)
        if SUCCESS_RE.search(text):
            return "applied"
        if LIMIT_RE.search(text):
            return "limit"
        if snapshot(self.d):
            return "chat"
        # Some listings only change the original Apply control to "Applied".
        if job and job_id_from_url(self.d.current_url) == job.id:
            if self.d.execute_script("""
                return [...document.querySelectorAll('#apply-button,#already-applied,.already-applied')]
                    .some(el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden'
                        && ['applied', 'already applied'].includes(el.innerText.trim().toLowerCase()));
            """) is True:
                return "applied"
        return "unknown"

    def _after_apply_click(self, job: Job) -> tuple[str, str]:
        end = time.monotonic() + 20
        state = "unknown"
        while time.monotonic() < end:
            time.sleep(0.5)
            state = self._state(job)
            if state != "unknown":
                break
        if state == "login":
            raise NeedLogin("Naukri asked to log in again")
        if state == "limit":
            raise DailyLimit("Naukri apply limit reached")
        if state == "applied":
            return "applied", ""
        if state == "chat":
            return self._chatbot(job)
        return "failed", "Apply clicked but no confirmation or questionnaire appeared"

    def _chatbot(self, job: Job) -> tuple[str, str]:
        previous = None
        count = 0
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            state = self._state(job)
            if state == "applied":
                return "applied", ""
            if state == "limit":
                raise DailyLimit("limit")
            if state == "login":
                raise NeedLogin("login")
            panel = snapshot(self.d)
            if not panel or panel["q"] == previous:
                time.sleep(.25)
                continue
            if count >= self.run_cfg["max_chat_steps"]:
                return "failed", "too many questionnaire steps"
            previous = panel["q"]
            if not respond(self.d, panel, self.answerer, job.description, human_type):
                self.unanswered.append(previous)
                return "failed", f"needs review: {previous[:120]}"
            count += 1
            deadline = time.monotonic() + 12
        return "failed", f"no progress or confirmation after: {str(previous)[:120]}"

    # ================================================================== run loop
    def _log(self, path: str, job: Job, status: str, note: str) -> None:
        self.seen.add(job.id)
        if self.run_cfg["dry_run"]:
            return
        if status == "skipped" and self.previous_skips.get(job.id) == note:
            return
        append_history(path, {"job_id": job.id, "title": job.title, "company": job.company, "location": job.location,
                              "experience": job.experience, "status": status, "note": note, "url": job.url})

    def _next_break(self) -> int:
        lo, hi = self.run_cfg["break_every_n_jobs"]
        return random.randint(int(lo), int(hi))

    def _maybe_break(self) -> None:
        self.since_break += 1
        if self.since_break >= self.break_after:
            secs = random.uniform(*map(float, self.run_cfg["break_seconds"]))
            logger.info("Taking a %d s break (looks more human).", secs)
            time.sleep(secs)
            self.since_break, self.break_after = 0, self._next_break()

    def limit_left(self) -> int:
        day = self.run_cfg["max_applies_per_day"] - applied_today(self.applied_csv)
        run = self.run_cfg["max_applies_per_run"] - self.stats["applied"]
        return min(day, run)

    def _page_candidates(self, listings):
        counts = Counter()
        candidates = []
        for job in listings:
            if job.id in self.encountered or (job.id in self.seen and job.id not in self.history):
                counts["duplicates"] += 1
                continue
            if job.id in self.seen:
                self.encountered.add(job.id)
                counts[self.history[job.id]] += 1
                continue
            self.encountered.add(job.id)
            candidates.append(job)
            counts["checked"] += 1
            if job.id in self.previous_skips:
                counts["rechecked"] += 1
        counts["listings"] = len(listings)
        self.stats.update(counts)
        logger.info("  %d to check (%d previous skips), %d repeats, %d applied before, "
                    "%d external history, %d prior failures, %d unconfirmed",
                    len(candidates), counts["rechecked"], counts["duplicates"], counts["already_applied"],
                    counts["external_history"], counts["failed_history"], counts["unconfirmed"])
        return candidates

    def run_once(self) -> None:
        self.ensure_login()
        if not self._resume_checked:
            self._resume_checked = True
            update_resume(self.d, self.cfg)
        s = self.cfg["search"]
        combos = [(k, l) for k in s["keywords"] for l in s["locations"]]
        if s.get("randomize_order"):
            random.shuffle(combos)
        initial = self.stats["applied"] + self.stats["dry_run"]
        if not self._search(combos):
            return
        if self.stats["applied"] + self.stats["dry_run"] == initial and s.get("expand_ai_search", True):
            keys = {re.sub(r"[^a-z0-9]+", " ", k.lower()).strip() for k in s["keywords"]}
            if keys & {"ai ml engineer", "ml ai engineer", "aiml engineer"}:
                extra = [k for k in ("AI Engineer", "Machine Learning Engineer", "GenAI Engineer")
                         if k.lower() not in keys]
                if extra and self.limit_left() > 0:
                    logger.info("No applications or dry-run matches. Trying related searches: %s", ", ".join(extra))
                    self._search([(k, loc) for k in extra for loc in s["locations"]])

    def _search(self, combos) -> bool:
        s = self.cfg["search"]
        for kw, loc in combos:
            pages = set()
            for page in range(1, int(s["max_pages_per_search"]) + 1):
                if self.limit_left() <= 0:
                    logger.info("Apply limit for this run/day reached.")
                    return False
                listings = self.collect_jobs(kw, loc, page)
                ids = frozenset(j.id for j in listings)
                jobs = self._page_candidates(listings)
                if ids and ids in pages:
                    logger.info("  Same job IDs as an earlier page for this search.")
                pages.add(ids)
                if not jobs:
                    continue
                for job in jobs:
                    if job.id in self.seen:
                        continue
                    if self.limit_left() <= 0:
                        logger.info("Apply limit for this run/day reached.")
                        return False
                    try:
                        st = self.process_job(job)
                    except NeedLogin:
                        self.encountered.discard(job.id)
                        self.ensure_login()
                        continue
                    except DailyLimit:
                        logger.info("Naukri says the apply limit is reached - stopping for today.")
                        return False
                    if st not in ("skipped",):
                        human_sleep(self.run_cfg["delay_between_jobs"])
                        self._maybe_break()
                    if self.cfg["run"]["stop_on_unanswered_question"] and self.unanswered:
                        return False

        return True

    def summary(self) -> str:
        s = self.stats
        out = (f"Listings: {s['listings']} | unique IDs: {len(self.encountered)} | repeats: {s['duplicates']} | "
               f"already applied: {s['already_applied']} | prior failures: {s['failed_history']} | "
               f"external history: {s['external_history']} | unconfirmed: {s['unconfirmed']} | "
               f"to evaluate: {s['checked']} (prior skips: {s['rechecked']})\n"
               f"Dry-run matches: {s['dry_run']} | Applied: {s['applied']} | external links saved: {s['external']} | skipped: {s['skipped']} | "
               f"failed: {s['failed']} | AI calls made by healing/answers: {self.h.ai.calls}")
        if self.h.healed_names:
            out += f"\nSelectors self-healed this run: {sorted(set(self.h.healed_names))}"
        if self.unanswered:
            out += "\nQuestions I could not answer (add facts to profile.extra_facts):\n  - " + "\n  - ".join(dict.fromkeys(self.unanswered))
        return out
