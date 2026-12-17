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

## Company applications with NVIDIA

Merge these keys into the existing `run` section of your local `user_config.json`.

```json
{
  "skip_external_apply": false,
  "headless": false,
  "external_auto_submit": true,
  "external_manual_prompt": false,
  "retry_manual_external": false,
  "external_domains": []
}
```

Configure `NVIDIA_API_KEY` or your local `ai.api_key`,
enable AI, and check the connection with `python run.py --test-ai`. Keep credentials
and applicant data out of Git. Check first_name, last_name, email, phone, current_city,
resume_path and other profile values. Use `profile.external_answers` for exact field
labels or radio group legends, for example `{"Office days": "Three"}`. Choose real
answers that match the employer's options.

- The default `skip_external_apply: true` only saves links. Dry runs never click a
  company button. With skipping disabled, automatic submission defaults to on for
  supported forms. To review in Chrome before final submission, set
  `external_auto_submit` to false and `external_manual_prompt` to true.
  Filling fields, attaching files and advancing steps can still send information to the site.
- For links you previously reviewed and skipped, use `retry_manual_external: true`
  for one run, then switch it back. This only affects jobs rediscovered in search.
  Confirmed submissions and recorded automatic submission attempts remain excluded.
- The bot checks HTTPS and compares the company name with the hostname. This is a
  heuristic, not proof of ownership. For a separate hiring portal, only add the exact
  hostname to `external_domains` after verifying it. Entries apply to all employers.
- Chrome loads the live page. A temporary index.html contains headings, labels, control
  types, dropdown choices and action text. NVIDIA receives that snapshot and the job
  title and employer. The bot omits scripts, hidden input values and cookies. It fills
  known answers locally and uploads the resume to the employer. Visible page text
  can still contain personal information.
- The bot looks for a matching job heading or position field, checks the action and
  values, and works through up to six steps. Supported controls include standard text,
  file, select, radio and ARIA combobox fields. Automatic submission requires a
  same-origin POST form, a verified email and resume, and successful field checks.
- Missing information, sign-in, CAPTCHA, OTP, consent, embedded forms and unsupported
  widgets can require manual review. By default the bot logs the reason and job link
  in `all excels/external_links.csv`, closes the page and moves on without waiting.
  Set `external_manual_prompt` to true only for interactive runs. In that mode type
  DONE only after successful submission, or press Enter to skip.
- Evanti Tech matches evanti.in specifically. Its generic CV form requires a shared
  CV link and personal consent. The bot leaves this form for manual review.
- The bot writes a per-job marker under `all excels/external_attempts` before the
  final click. It counts an automated application only after a new confirmation
  message appears. Check unconfirmed attempts with the employer before retrying.

## Why a search can find listings but apply to none

The page count includes repeated results. Each run reports unique job IDs, repeats,
previous applications, external review history, earlier failures and unconfirmed
attempts separately. These counts cover the whole bot session.

Keep the CSV files in place. At startup the bot rechecks previous filter skips against
your current settings. It keeps confirmed applications, possible submissions and
external attempt markers protected. A repeated skip for the same reason does not
append another row. Each job ID is evaluated at most once per session unless login
must be restored.

If the keywords include AI ML Engineer or AI/ML Engineer and no applications or
dry-run matches result, the bot also tries AI Engineer, Machine Learning Engineer
and GenAI Engineer. It keeps the original locations, page limits, filters and
application caps. Set `"expand_ai_search": false` in `search` to disable this.
