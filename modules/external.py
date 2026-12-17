"""Hand company applications to the user without claiming a submission."""
import re
import time
from urllib.parse import urlsplit

from selenium.common.exceptions import WebDriverException


def company_label(text):
    return bool(re.search(r"\bcompany(?:['’]s)?\s*(?:web\s*)?site\b|\bemployer(?:['’]s)?\s+website\b",
                          text or "", re.I))


def seen_jobs(applied, failed, external, skip):
    seen = {row["job_id"] for row in applied}
    for row in failed:
        if not skip and row.get("note") == "no Apply button found even after self-healing":
            continue
        seen.add(row["job_id"])
    for row in external:
        if skip or row.get("note", "").startswith("Opened for manual review"):
            seen.add(row["job_id"])
    return seen


def handoff(driver, button, run):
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
        button.click()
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
