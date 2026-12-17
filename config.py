"""
Configuration for the Naukri auto-applier.

Everything lives in user_config.json (edit it by hand). Any key you leave out
falls back to the defaults below. Environment variables override secrets:
    NVIDIA_API_KEY, NAUKRI_USERNAME, NAUKRI_PASSWORD
"""
import copy
import json
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
USER_CONFIG_PATH = os.path.join(ROOT, "user_config.json")

DEFAULTS = {
    "account": {
        "username": "",
        "password": "",
        # True  = you log in by hand ONCE in the Chrome window the bot opens; the session is
        #         kept in the bot's own Chrome profile so you are not asked again. Safest
        #         (no scripted password typing, no captcha trouble).
        # False = the bot types username/password for you when logged out.
        "manual_login": True,
    },
    "ai": {
        "enabled": True,
        "base_url": "https://integrate.api.nvidia.com/v1",
        "model": "nvidia/nemotron-3-ultra-550b-a55b",
        "api_key": "",
        "temperature": 0.2,
        "top_p": 0.95,
        "max_tokens": 2048,
        "enable_thinking": False,   # True = slower, may be more accurate for hard questions
        "timeout": 120,
    },
    "profile": {
        "first_name": "", "last_name": "", "email": "", "phone": "",
        "current_city": "", "preferred_locations": [],
        "total_experience_years": 1,
        "skill_years": {},              # e.g. {"python": 1.5, "fastapi": 1}
        "skills": [],
        "current_ctc_lpa": 0,           # in lakhs per annum, e.g. 3.6
        "expected_ctc_lpa": 0,
        "notice_period_days": 30,
        "current_company": "", "current_role": "",
        "education": "",
        "headline": "", "summary": "",
        "resume_path": "",
        "willing_to_relocate": "Yes",
        "comfortable_with_office": "Yes",
        "work_authorization": "Yes",
        "extra_facts": "",              # free text the AI may use when answering
    },
    "search": {
        "keywords": ["AI Engineer", "Machine Learning Engineer", "GenAI Developer", "Python Developer", "Python Backend Developer"],
        "target_roles": [],  # optional narrower list of role phrases
        "min_skill_matches": 2,
        "fallback_skills": ["Python", "FastAPI", "PostgreSQL", "SQL", "LangChain", "LangGraph", "LLM", "LLMs", "RAG", "machine learning", "NLP", "generative AI", "OCR", "deep learning"],
        "locations": ["India"],
        "experience": 1,                # Naukri's "experience" filter (years)
        "job_age_days": 7,              # 1, 3, 7, 15, 30 or 0 for any
        "work_mode": [],                # any of: "remote", "hybrid", "office"
        "max_pages_per_search": 3,
        "max_required_min_experience": 3,   # skip jobs asking for more than this many years minimum
        "stretch_years": 0.5,           # also try jobs asking this much more than your experience
        "skip_title_words": ["intern", "trainee", "sales", "telecaller", "manager", "director", "lead", ".net", "php"],
        "skip_company_words": [],
        "skip_description_words": [],
        "require_title_any": [],        # if non-empty, title must contain one of these
        "randomize_order": True,
    },
    "run": {
        "update_resume_on_start": True,
        "dry_run": False,               # True = go through everything but never press Apply
        "headless": False,              # headless is easier to detect, keep False
        "max_applies_per_run": 20,
        "max_applies_per_day": 40,
        "run_non_stop": False,
        "repeat_wait_minutes": [45, 90],
        "delay_between_actions": [1.2, 3.5],     # seconds, random range
        "delay_between_jobs": [8, 25],           # seconds, random range
        "break_every_n_jobs": [5, 9],            # take a longer break after this many jobs (random)
        "break_seconds": [60, 170],
        "profile_dir": "",              # "" = ~/.naukri-bot-profile
        "use_undetected_chromedriver": True,
        "chrome_version_main": None,    # e.g. 147 to pin the driver, None = auto
        "login_wait_seconds": 300,
        "max_chat_steps": 25,
        "skip_external_apply": True,
        "stop_on_unanswered_question": False,   # False = apply what you can, log the rest
    },
    "healing": {
        "enabled": True,
        "dir": "healing",               # failed pages are saved as .html (+ .png) in healing/html
        "max_heals_per_run": 20,
        "max_attempts_per_element": 2,
        "max_html_chars": 45000,
        "max_unstick_steps": 6,
    },
}


def _merge(base: dict, over: dict) -> dict:
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load(path: str = USER_CONFIG_PATH) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            _merge(cfg, json.load(f))
    except FileNotFoundError:
        pass
    env = os.environ
    if env.get("NVIDIA_API_KEY"):   cfg["ai"]["api_key"] = env["NVIDIA_API_KEY"]
    if env.get("NAUKRI_USERNAME"):  cfg["account"]["username"] = env["NAUKRI_USERNAME"]
    if env.get("NAUKRI_PASSWORD"):  cfg["account"]["password"] = env["NAUKRI_PASSWORD"]
    # keys pasted from chat/docs often carry stray whitespace
    cfg["ai"]["api_key"] = (cfg["ai"].get("api_key") or "").strip()
    cfg["root"] = ROOT
    return cfg


def path(cfg: dict, *parts: str) -> str:
    p = os.path.join(cfg["root"], *parts)
    return p
