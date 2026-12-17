"""Naukri auto applier.   python run.py [--dry-run] [--login-only] [--heal-html FILE --element NAME]"""
import argparse
import random
import sys
import time

import config
from modules.ai import NvidiaClient
from modules.util import logger, setup_logging


def main() -> int:
    ap = argparse.ArgumentParser(description="Naukri auto applier")
    ap.add_argument("--dry-run", action="store_true", help="open jobs, never press Apply")
    ap.add_argument("--login-only", action="store_true", help="just open Naukri so you can log in once, then exit")
    ap.add_argument("--max", type=int, help="max applications this run")
    ap.add_argument("--heal-html", help="offline: ask the AI for selectors from a saved healing/html/*.html file")
    ap.add_argument("--element", help="with --heal-html: element name from modules/naukri.py ELEMENTS")
    ap.add_argument("--test-ai", action="store_true", help="check that the NVIDIA API key works")
    a = ap.parse_args()

    cfg = config.load()
    setup_logging(config.path(cfg, "logs"))
    ai = NvidiaClient(cfg)

    if a.test_ai:
        print(ai.chat("Reply with exactly: OK", max_tokens=20))
        return 0
    if a.heal_html:
        from modules.naukri import ELEMENTS
        from modules.selfheal import offline_heal
        name = a.element or "apply_button"
        print(offline_heal(ai, cfg, ELEMENTS, name, a.heal_html))
        return 0
    if a.dry_run:
        cfg["run"]["dry_run"] = True
    if a.max:
        cfg["run"]["max_applies_per_run"] = a.max
    if not ai.enabled:
        logger.info("NOTE: AI is off (no api_key) - rule-based answers only and NO self-healing.")

    from modules.browser import close_driver, create_driver
    from modules.naukri import NaukriBot
    driver = None
    try:
        driver = create_driver(cfg)
        bot = NaukriBot(driver, cfg, ai)
        if a.login_only:
            bot.ensure_login()
            logger.info("Logged in and the session is saved in the bot's Chrome profile. You can close this.")
            return 0
        while True:
            bot.run_once()
            logger.info("\n" + bot.summary())
            if not cfg["run"]["run_non_stop"] or bot.limit_left() <= 0:
                break
            wait = random.uniform(*map(float, cfg["run"]["repeat_wait_minutes"])) * 60
            logger.info("Next round in %d min.", wait / 60)
            time.sleep(wait)
    except KeyboardInterrupt:
        logger.info("Stopped by user.")
    finally:
        close_driver(driver)
    return 0


if __name__ == "__main__":
    sys.exit(main())
