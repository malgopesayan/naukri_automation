# Naukri Auto Applier (self-healing)

Same idea as the LinkedIn bot: your own Chrome, your own account, applies to matching jobs,
answers the recruiter questions (rules first, NVIDIA Nemotron for the rest), logs everything to CSV.

## Run
1. Install Python 3.10+ and Google Chrome.
2. Edit `user_config.json` (profile, keywords, locations, resume path, caps).
3. **First time only:** `start.bat` (Windows) / `./start.sh` (Linux) / `start.command` (Mac) with `--login-only`
   -> log in to Naukri in the Chrome window. The session stays in the bot's own Chrome profile
   (`~/.naukri-bot-profile`), so you are not asked again.
4. Try safe first: `start.bat --dry-run` (opens jobs, never presses Apply).
5. Real run: `start.bat` (or `--max 5` for a small first run).

Other commands: `python run.py --test-ai` (checks the NVIDIA key),
`python run.py --heal-html healing/html/<file>.html --element apply_button` (offline selector repair).

Results: `all excels/applied.csv`, `failed_or_skipped.csv`, `external_links.csv` (jobs that only apply on the company site).

## Self-healing
When an element isn't found (Naukri changed a class/id) and selector repair is enabled:
1. the whole page is saved to `healing/html/<time>_<name>.html` (+ `.png`),
2. a cleaned copy goes to `nvidia/nemotron-3-ultra-550b-a55b`,
3. it proposes CSS selectors; each selector is **verified on the live page** before use,
4. working fixes are cached in `healing/learned_selectors.json` and tried first next time.
Unrecognized application states stop for review. A page-level AI action is no longer used to force a questionnaire forward.
Limits per run are in `healing` in `config.py`.

## "Not detected" - what is and isn't done
Done: headed real Chrome, undetected-chromedriver, persistent profile (same device every day), no scripted login by default,
mouse glides + key-by-key typing + gradual scrolling, random delays, longer breaks every 5-9 jobs, opens jobs by clicking
them in a new tab like a person, caps (20/run, 40/day). **No tool can promise it is undetectable** - keep the caps low,
don't run 24/7, and use it only on your own account. Automation may be against Naukri's terms; that risk is yours.

## Tuning
`user_config.json` overrides defaults in `config.py` (every option is documented there):
`search.skip_title_words`, `search.max_required_min_experience`, `run.max_applies_per_day`, `profile.extra_facts`
(put facts here that the AI may use for odd questions). Questions the bot could not answer are listed at the end of a run.

## Tests
`pip install -r requirements-dev.txt && pytest` runs unit tests and an end-to-end run in real Chrome against a local fake Naukri.

## Resume update on startup

Put your resume in the ignored `resumes` folder inside the project, or keep it outside the repository.
Set the existing `resume_path` inside `profile` in your local `user_config.json`, for example
`"resume_path": "resumes/Sayan.pdf"`. Windows absolute paths with forward slashes also work.
Supported extensions are PDF, DOC, DOCX and RTF, subject to Naukri's upload limits.

Each normal launch attempts to replace your profile resume after login, before searching.
Repeat rounds in the same process, dry runs and login-only sessions do not re-upload.
Set `"update_resume_on_start": false` inside `run` to disable it.
If the file is missing or the upload is unconfirmed, the bot continues searching
and may apply with the previous resume. Check the log and your Naukri profile.

## Choosing suitable roles

Search keywords control discovery. Your existing local keywords override the new defaults.
The bot checks each card and the detail heading for junior AI/ML, data science, GenAI,
Python and backend roles. It skips senior or unrelated titles, mismatched listed locations,
and detected minimum experience above the lower of your profile experience and search cap.
An empty description, missing detail title or redirected job ID also prevents Apply.
Backend roles need Python, FastAPI, Django or Flask in the description.

Merge these examples into your existing local settings only if they fit your search.

```json
{
  "profile": {
    "total_experience_years": 1.5,
    "skills": ["Python", "FastAPI", "PostgreSQL", "LangChain", "LangGraph", "LLM", "RAG"]
  },
  "search": {
    "keywords": ["AI Engineer", "Machine Learning Engineer", "GenAI Developer", "Python Developer", "Python Backend Developer"],
    "target_roles": [],
    "min_skill_matches": 2
  }
}
```

An empty target_roles allows all supported families. Set it to a narrower list of title
phrases such as ["AI Engineer", "ML Engineer"] if needed. The existing require_title_any
filter also applies. Description matches use distinct phrases from skills and skill_years.
When both are empty the bot uses search.fallback_skills. These checks use text patterns
and can miss valid jobs. Use `python run.py --dry-run` to preview decisions without
changing history, uploading a resume or applying.

For relocation questions verify profile.current_city and profile.willing_to_relocate
("Yes" or "No", default "Yes") before starting. The bot uses the active panel's
controls and waits for Save to become enabled. A stalled or unanswered prompt is
recorded in failed_or_skipped.csv. Review it manually before retrying.

## Company applications

In the existing `run` object in `user_config.json`, set `"skip_external_apply": false`
and `"headless": false`. Use a normal interactive terminal. The startup log should say
`Company applications: manual review in Chrome`. The default is to save links only.
A dry run does not click company buttons.

For matching jobs with a company-site button, the bot opens the employer site and pauses.
Complete the form yourself. In the terminal, type DONE and press Enter only after
submitting. Press Enter without typing to skip. Continuing closes the application page.
Confirmed submissions count toward your application limit. Unconfirmed links stay in
`all excels/external_links.csv`. Previously saved links and old missing-button failures
are eligible again when rediscovered. Previously reviewed and applied jobs remain excluded.
