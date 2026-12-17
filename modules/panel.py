"""Read one currently visible recruiter prompt and its controls in a single DOM snapshot."""
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.common.keys import Keys

from modules.answers import field_length

SNAPSHOT = r"""
const visible = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
const text = e => (e.innerText || e.getAttribute('aria-label') || e.value || '').trim();
const find = (root, sel) => Array.from(root.querySelectorAll(sel)).filter(visible);
const roots = find(document, '[class*="chatbot" i], [role="dialog"], [class*="drawer" i], [class*="questionnaire" i], [aria-modal="true"]');
for (const el of find(document,'input[type=radio], [role=radio], .ssrc__radio-btn-container, .botMsg, .botItem')) {
  for(let p=el.parentElement; p && p!==document.body; p=p.parentElement) {
    if (/recruiter.s questions|skip this question/i.test(p.innerText) && /\?/.test(p.innerText)) {
      roots.push(p); if (/^(save|next|submit)$/im.test(p.innerText)) break;
    }
  }
}
let pending = null;
for (const root of new Set(roots)) {
  const lines = root.innerText.split(/\n+/).map(s=>s.trim()).filter(Boolean);
  const messages = find(root,'.botMsg, [class*="botMsg"], [class*="botItem"], [class*="botMessage"], [class*="questionText" i], legend, [data-testid="question"]');
  const q = messages.map(text).filter(Boolean).pop() || lines.filter(l=>l.endsWith('?')).pop();
  if (!q) continue;
  let choices = find(root,'label, [role=radio], [role=checkbox], .ssrc__radio-btn-container, [class*="chatbot_Chip"], .chipsContainer .chip, [class*="chipItem"], [class*="radioOption" i], [class*="radio-btn" i], button, [role=button]');
  choices = choices.filter(e=>text(e) && !/^(save|next|send|submit|continue|close|cancel|skip.*|x|×)$/i.test(text(e))
    && (!e.matches('button,[role=button]') || /^(yes|no)$/i.test(text(e)))
    && !e.matches(':disabled,[aria-disabled=true]'));
  for (const r of root.querySelectorAll('input[type=radio], input[type=checkbox]')) {
    if(r.disabled || choices.some(c=>c.contains(r) || c.control===r)) continue;
    let el = r.parentElement;
    while(el && el!==root && !text(el)) el=el.parentElement;
    if(el && el!==root && visible(el) && !/^skip/i.test(text(el)) &&
       el.querySelectorAll('input').length===1) choices.push(el);
  }
  if (!choices.length) choices=find(root,'div,span,li').filter(e=>/^(yes|no)$/i.test(text(e)));
  choices=choices.filter(e=>!choices.some(c=>c!==e && e.contains(c)));
  const input=find(root,'textarea, [contenteditable=true], input[type=text], input[type=number],input[type=tel],input:not([type])').filter(e=>!e.disabled).pop();
  const send=find(root,'button, [role=button], input[type=submit], .sendMsg, [class*="sendMsg"], div, span')
    .filter(e=>/^(save|next|send|submit|continue)$/i.test(text(e)))
    .map(e=>e.closest('button,[role=button],input[type=submit],.sendMsg,[class*="sendMsg"]') || e).pop();
  if(!choices.length && !input) continue;
  const enabled=send && !send.closest(':disabled,[aria-disabled=true],[class*="disabled" i]');
  const result = {q, options:choices, labels:choices.map(text), input:input||null,
          maxChars:input && input.maxLength >= 0 ? input.maxLength : null,
          value:input ? (input.value ?? input.innerText) : null,
          multi:!!root.querySelector('input[type=checkbox],[role=checkbox]'),
          send:enabled?send:null, hasSend:!!send};
  if (send) return result;
  pending = pending || result;
}
return pending;
"""


def snapshot(driver):
    return driver.execute_script(SNAPSHOT)


def respond(driver, panel, answerer, description, type_text):
    q, labels = panel["q"], panel["labels"]
    if len(set(labels)) != len(labels):
        return False
    multi = panel["multi"] or "select all" in q.lower()
    limit = panel.get("maxChars") if not labels else None
    if limit == 0:
        return False
    answer = answerer.answer(q, labels or None, multi=multi, job_ctx=description, max_chars=limit)
    if not answer:
        return False
    try:
        if labels:
            picks = answer if isinstance(answer, list) else [answer]
            if not all(p in labels for p in picks) or (not multi and len(picks) != 1):
                return False
            for pick in dict.fromkeys(picks):
                option = panel["options"][labels.index(pick)]
                option.click()
        else:
            # Never shorten factual profile values or save a silently clipped answer.
            if limit is not None and field_length(str(answer)) > limit:
                return False
            type_text(panel["input"], str(answer))

        def ready(d):
            current = snapshot(d)
            if current and current["q"] != q:
                return "advanced"
            if not labels and current and current.get("value") != str(answer):
                return False
            if current and current["send"]:
                return current["send"]
            if not current and not panel["hasSend"]:
                return "advanced"
            return False

        if not labels and not panel["hasSend"]:
            current = snapshot(driver)
            if not current or current["q"] != q or current.get("value") != str(answer):
                return False
            current["input"].send_keys(Keys.ENTER)
            return True
        button = WebDriverWait(driver, 4, poll_frequency=.15).until(ready)
        if button != "advanced":
            button.click()
        return True
    except (StaleElementReferenceException, TimeoutException):
        return bool((snapshot(driver) or {}).get("q") != q)
