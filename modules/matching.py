"""Deterministic checks before opening a result and again before applying."""
import re


def words(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def contains(text, term):
    key = words(term)
    return bool(key) and f" {key} " in f" {words(text)} "


def min_required_experience(text):
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:[-–—]|\bto\b)\s*\d+|"
                      r"(\d+(?:\.\d+)?)\s*\+?\s*(?:yrs?|years?)\b", text or "", re.I)
    return float(match.group(1) or match.group(2)) if match else None


def role(title):
    t = words(title)
    if re.search(r"\b(senior|sr|lead|principal|staff|architect|manager|head|director|"
                 r"internship|intern|trainer|faculty|recruiter|sales|support|qa|test|testing|"
                 r"tester|frontend|front end|full stack|fullstack|devops|analyst|annotation|"
                 r"java|php|dotnet|node js|nodejs|angular|react|dot net|net)\b", t):
        return None
    if not re.search(r"\b(engineers?|developers?|scientists?|programmers?|specialists?)\b", t):
        return None
    if re.search(r"\b(ai|ml|aiml|genai|gen ai|generative ai|machine learning|artificial intelligence|"
                 r"llm|nlp|deep learning|data science|data scientist|computer vision)\b", t):
        return "AI/ML"
    if re.search(r"\b(python|fastapi|django|flask|back ?end)\b", t):
        return "Python/backend"
    return None


# Normalize abbreviations on both sides without counting aliases twice.
_SKILL_ALIASES = {
    "machine learning": ("ml", "aiml"),
    "artificial intelligence": ("ai",),
    "generative ai": ("gen ai", "genai", "generative artificial intelligence"),
    "llm": ("llms", "large language model", "large language models"),
    "nlp": ("natural language processing",),
    "rag": ("retrieval augmented generation",),
    "postgresql": ("postgres", "postgre sql"),
    "fastapi": ("fast api",),
    "langchain": ("lang chain",),
    "langgraph": ("lang graph",),
    "python": ("python3",),
}


def skill_hits(skills, description):
    text = " " + words(description) + " "
    canonical = {alias: key for key, aliases in _SKILL_ALIASES.items() for alias in aliases}
    keys = {canonical.get(k, k) for k in map(words, skills) if k}
    return sorted(k for k in keys
                  if any(f" {term} " in text for term in (k, *_SKILL_ALIASES.get(k, ()))))


def mismatch(job, cfg, detail=False):
    s = cfg["search"]
    family = role(job.title)
    if not family:
        return "outside junior AI/ML and Python/backend roles"
    if s.get("target_roles") and not any(contains(job.title, k) for k in s["target_roles"]):
        return "outside configured target roles"
    # Keep the user's explicit title allow-list as a further restriction.
    if s["require_title_any"] and not any(contains(job.title, k) for k in s["require_title_any"]):
        return "title outside require_title_any"
    locations = s["locations"]
    if job.location and locations and not any(
        loc.strip().lower() in ("", "india", "any", "all") or contains(job.location, loc)
        or (loc.lower() in ("remote", "wfh", "work from home")
            and re.search(r"remote|work from home|wfh", job.location, re.I))
        for loc in locations
    ):
        return "outside search locations"
    # stretch_years allows slightly senior postings without overstating experience in answers.
    limit = min(float(s["max_required_min_experience"]),
                float(cfg["profile"]["total_experience_years"]) + float(s.get("stretch_years", 0)))
    minimum = min_required_experience(job.experience)
    if minimum is not None and minimum > limit:
        return f"needs {minimum:g}+ years (listing says '{' '.join(job.experience.split())}', limit {limit:g})"
    if not detail:
        return None
    if not job.description.strip():
        return "no job description to verify"
    # A description sentence only overrides Naukri's own range when it asks for more than that range.
    upper = re.search(r"\d+(?:\.\d+)?\s*(?:-|–|—|\bto\b)\s*(\d+(?:\.\d+)?)", job.experience or "")
    ceiling = max(limit, float(upper.group(1))) if upper else limit
    for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(?:(?:-|–|—|to)\s*\d+(?:\.\d+)?)?"
                         r"\s*\+?\s*(?:years?|yrs?)\b(?:\s+of)?\s+(?:relevant |professional |work |hands-on )*experience"
                         r"|\b(?:experience\s*[:\-]|minimum(?: of)?|at least)\s*(\d+(?:\.\d+)?)"
                         r"\s*(?:(?:-|–|—|to)\s*\d+)?\s*\+?\s*(?:years?|yrs?)\b",
                         job.description, re.I):
        required = float(m.group(1) or m.group(2))
        # Company biographies often say "we have 25 years of experience".
        prefix = job.description[max(0, m.start() - 120):m.start()]
        if m.group(1) and re.search(
                r"\b(?:we have|our team has|(?:company|firm|organization|organisation|team) "
                r"(?:has|with|brings)|combined|collective|backed by)\s+"
                r"(?:(?:over|more than|nearly|around|a combined)\s+)?$", prefix, re.I):
            continue
        if required > ceiling:
            return f"description requires {required:g}+ years"
    if family == "Python/backend" and not skill_hits(
            ("python", "fastapi", "django", "flask"), job.description):
        return "no Python stack in backend description"
    skills = cfg["profile"].get("skills") or []
    if isinstance(skills, str):
        skills = re.split(r"[,;|]", skills)
    skills = list(skills) + list(cfg["profile"].get("skill_years") or {}) or s["fallback_skills"]
    hits = skill_hits(skills, job.description)
    if len(hits) < max(1, int(s["min_skill_matches"])):
        return "insufficient matching skills: " + (", ".join(hits) or "none")
    return None
