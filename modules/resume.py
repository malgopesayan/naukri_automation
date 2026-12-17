"""Upload the configured local resume once per bot session."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.support.ui import WebDriverWait

from modules.util import logger

PROFILE = "https://www.naukri.com/mnjuser/profile"
INPUT = ("input#attachCV[type=file], input#attachCV_Old[type=file], "
         "#resumeUpload input[type=file], .resumeUpload input[type=file], "
         "input[type=file][name='resume']")
SUCCESS = re.compile(r"(?:resume|cv).{0,60}(?:uploaded|updated|attached) successfully"
                     r"|(?:resume|cv).{0,40}successfully (?:uploaded|updated|attached)"
                     r"|(?:successfully (?:uploaded|updated)|uploaded successfully).{0,30}(?:resume|cv)", re.I)


def on_profile(driver):
    url = urlsplit(driver.current_url)
    return (url.scheme == "https" and url.hostname in ("www.naukri.com", "naukri.com")
            and url.path.rstrip("/") == "/mnjuser/profile")


def confirmations(driver):
    return {line for line in driver.find_element("tag name", "body").text.splitlines()
            if SUCCESS.search(line)}


def update_resume(driver, cfg):
    run = cfg["run"]
    if run["dry_run"] or not run.get("update_resume_on_start", True):
        logger.info("Resume upload skipped (dry run or disabled).")
        return False
    value = (cfg["profile"].get("resume_path") or "").strip()
    if not value:
        logger.info("Resume upload skipped. Set profile.resume_path in user_config.json.")
        return False
    stage = "reading resume"
    try:
        path = Path(cfg["root"]) / Path(os.path.expandvars(value)).expanduser()
        if (path.suffix.lower() not in {".pdf", ".doc", ".docx", ".rtf"}
                or not path.is_file() or not path.stat().st_size):
            logger.warning("Resume skipped. Check profile.resume_path and file format.")
            return False
        logger.info("Updating Naukri resume before job search.")
        stage = "finding the resume upload field"
        driver.get(PROFILE)
        wait = WebDriverWait(driver, 20, poll_frequency=0.25)
        field = wait.until(lambda d: on_profile(d) and d.find_element("css selector", INPUT))
        previous = confirmations(driver)
        if not on_profile(driver):
            logger.warning("Resume skipped. Browser left the Naukri profile.")
            return False
        stage = "sending the resume"
        field.send_keys(str(path.resolve()))
        stage = "waiting for upload confirmation"
        wait.until(lambda d: on_profile(d) and confirmations(d) - previous)
        logger.info("Naukri confirmed the resume update.")
        return True
    except TimeoutException:
        logger.warning("Resume update unconfirmed. Timed out %s. Check your profile.", stage)
    except (OSError, WebDriverException, ValueError, RuntimeError) as exc:
        logger.warning("Resume update unconfirmed while %s (%s).", stage, type(exc).__name__)
    return False
