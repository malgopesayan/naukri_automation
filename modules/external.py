"""Open company sites and fall back to manual review for unsupported applications."""
import re
import time
from urllib.parse import urlsplit

from modules.company_form import automate
from modules.util import logger
from selenium.common.exceptions import (ElementClickInterceptedException,
                                        StaleElementReferenceException, WebDriverException)
from selenium.webdriver.common.by import By


def company_label(text):
    return bool(re.search(r"\bcompany(?:['’]s)?\s*(?:web\s*)?site\b|\bemployer(?:['’]s)?\s+website\b",
                          text or "", re.I))


def history_reasons(applied, failed, external, skip, retry_manual=False):
    """Only exclude jobs with a reason to avoid another attempt across launches."""
    blocked = {}
    for row in external:
        note = row.get("note", "")
        if note.startswith("Submission "):
            blocked[row["job_id"]] = "unconfirmed"
        elif skip or (not retry_manual and note.startswith(("Opened for manual review", "Needs review at"))):
            blocked.setdefault(row["job_id"], "external_history")
    for row in failed:
        note = row.get("note", "")
        if note == "already applied":
            blocked[row["job_id"]] = "already_applied"
        elif (row.get("status") == "skipped" or note == "daily limit reached"
              or (not skip and note == "no Apply button found even after self-healing")):
            # No submission occurred. Evaluate again with current profile and filters.
            continue
        else:
            blocked.setdefault(row["job_id"], "failed_history")
    for row in applied:
        blocked[row["job_id"]] = "already_applied"
    return blocked


def seen_jobs(applied, failed, external, skip, retry_manual=False):
    return set(history_reasons(applied, failed, external, skip, retry_manual))


# Inspect the actual click point, including sticky headers and transient overlays.
# Only the external-navigation control can receive the DOM click fallback.
_CHECK_TARGET = """
const el = arguments[0];
const visible = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
if ([...document.querySelectorAll(
    'dialog[open],[aria-modal="true"],[role="dialog"],iframe[src*="captcha"],input[type=password],input[autocomplete="one-time-code"]'
)].some(visible)) return 'modal or sign-in challenge';
if (el.closest('[disabled],[inert],[aria-disabled="true"]')) return 'disabled';
const rect = el.getBoundingClientRect();
const top = document.elementFromPoint(
    (Math.max(0,rect.left) + Math.min(innerWidth,rect.right))/2,
    (Math.max(0,rect.top) + Math.min(innerHeight,rect.bottom))/2);
if (!top) return 'off screen';
if (el.contains(top)) return '';
return top.tagName.toLowerCase() + (top.id ? '#' + top.id.slice(0,50) : '');
"""


def _company_target(button):
    return (button.get_attribute("id") == "company-site-button" or
            company_label(button.text or button.get_attribute("aria-label")))


def open_company(driver, button):
    original_url = driver.current_url
    original_tabs = set(driver.window_handles)
    blocker = "unavailable"
    for attempt in range(5):
        if driver.current_url != original_url or set(driver.window_handles) != original_tabs:
            return ""  # Navigation already started. Never click twice.
        try:
            if button is None:
                candidates = [e for e in driver.find_elements(
                    By.CSS_SELECTOR, '#company-site-button,button,a,[role="button"]')
                    if e.is_displayed() and _company_target(e)]
                if len(candidates) != 1:
                    return "Company link changed and could not be uniquely identified"
                button = candidates[0]
            if not button.is_displayed() or not button.is_enabled():
                button = None
                blocker = "hidden or disabled"
                time.sleep(.3)
                continue
            driver.execute_script(
                "arguments[0].scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})", button)
            time.sleep(.15)
            blocker = driver.execute_script(_CHECK_TARGET, button)
            if not blocker:
                try:
                    button.click()
                    return ""
                except ElementClickInterceptedException:
                    # A banner can move between hit-testing and the native click.
                    blocker = driver.execute_script(_CHECK_TARGET, button) or "moving overlay"
            if attempt == 0:
                logger.info("Company button covered by %s. Waiting for it to clear.", blocker)
            if (attempt == 4 and blocker not in ("disabled", "off screen", "modal or sign-in challenge")
                    and _company_target(button)):
                logger.info("Company button still covered by %s. Opening the verified control directly.", blocker)
                driver.execute_script("arguments[0].click()", button)
                return ""
        except StaleElementReferenceException:
            button = None
            blocker = "page re-render"
        time.sleep(.35)
    return f"Company button blocked by {blocker}. Check the Naukri page."


def handoff(driver, button, run, job=None, cfg=None, ai=None):
    if run["skip_external_apply"]:
        return "external", driver.current_url
    if run["dry_run"]:
        return "dry_run", "would open company site"
    if run.get("headless"):
        return "external", "Company site requires a visible browser. Set run.headless to false."
    original = driver.current_window_handle
    before = set(driver.window_handles)
    origin = urlsplit(driver.current_url).hostname
    company_tab = None
    try:
        reason = open_company(driver, button)
        if reason:
            return "external", reason
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            handles = driver.window_handles
            for tab in [h for h in handles if h not in before or h == original]:
                try:
                    driver.switch_to.window(tab)
                    url = urlsplit(driver.current_url)
                except WebDriverException:
                    continue
                host = url.hostname
                if (url.scheme not in ("http", "https") or not host or host == origin
                        or host == "naukri.com" or host.endswith(".naukri.com")):
                    continue
                company_tab = tab
                logger.info("Company page opened at %s", host)
                if job and cfg and ai and ai.enabled:
                    outcome = automate(driver, job, cfg, ai)
                    if outcome[0] != "review":
                        return outcome
                    reason = outcome[1]
                else:
                    reason = "NVIDIA disabled or API key missing"
                if run.get("external_manual_prompt", False) is not True:
                    return "external", f"Needs review at {host}: {reason}. Continuing without submission."
                logger.info("Company application needs review: %s", reason)
                print(f"Company application opened at {host}. Review and complete it in Chrome.")
                reply = input("Type DONE only if you submitted it, or press Enter to skip and close the page: ")
                if reply.strip().lower() == "done":
                    return "applied", f"Company submission confirmed by user at {host}"
                return "external", f"Opened for manual review at {host}. Submission unconfirmed."
            time.sleep(.25)
        return "external", "Company redirect not detected. Check the link or popup settings."
    except EOFError:
        return "external", "Interactive terminal required for company applications."
    except WebDriverException as exc:
        return "external", f"Could not open company application ({type(exc).__name__})"
    finally:
        if company_tab and company_tab != original and company_tab in driver.window_handles:
            try:
                driver.switch_to.window(company_tab)
                driver.close()
            except WebDriverException:
                pass
        if original in driver.window_handles:
            driver.switch_to.window(original)
