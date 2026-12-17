from modules.browser import create_driver,close_driver
from modules.panel import snapshot,respond
from modules.answers import Answerer
import config
from unittest.mock import Mock
from urllib.parse import quote


def test_native_radio_footer(tmp_path):
    cfg=config.load(str(tmp_path / "empty.json"))
    cfg["run"].update(headless=True,profile_dir=str(tmp_path / "profile"))
    cfg["profile"].update(current_city="Pune",willing_to_relocate="No")
    driver=create_driver(cfg,plain=True)
    try:
        driver.get("data:text/html,"+quote("""<button onclick="document.title='outside'">Save</button>
        <section><div>Kindly answer all the recruiter's questions</div>
        <div>Are you currently residing in Chennai or willing to relocate to Chennai?</div>
        <div><label><input name='x' type='radio'>Yes</label>
        <label><input name='x' type='radio'>No</label>
        <label><input name='x' type='radio'>Skip this question</label></div>
        <footer><button disabled id='submitBtn' onclick="document.title=document.querySelector(':checked').parentElement.innerText">Save</button></footer>
        </section><script>document.onchange=()=>setTimeout(()=>submitBtn.disabled=false,300)</script>"""))
        panel=snapshot(driver)
        assert panel["labels"]==["Yes","No"],panel
        assert respond(driver,panel,Answerer(cfg,Mock(enabled=False)),"",None)
        assert driver.title=="No",driver.title
        print("Native radio and separate footer passed")
    finally:
        close_driver(driver)


def test_popup_rewrites_long_answer_before_typing():
    ai = Mock(enabled=True)
    short = "Use OCR and validate extracted fields."
    ai.ask_json.side_effect = [{"answer": "long " * 30}, {"answer": short}]
    panel = dict(q="How would you extract data from PDFs?", labels=[], multi=False,
                 input=Mock(), maxChars=40, hasSend=True, send=Mock())
    driver = Mock()
    driver.execute_script.return_value = dict(panel, value=short)
    type_text = Mock()
    assert respond(driver, panel, Answerer(config.load("missing.json"), ai), "", type_text)
    assert "40 characters" in ai.ask_json.call_args.kwargs["system"]
    type_text.assert_called_once_with(panel["input"], short)
    panel["send"].click.assert_called_once()


def test_hidden_limit_and_overlong_retry():
    ai = Mock(enabled=True)
    ai.ask_json.return_value = {"answer": "a" * 99 + "😀"}
    assert Answerer(config.load("missing.json"), ai).answer("Explain OCR?") is None
    assert "100 characters" in ai.ask_json.call_args.kwargs["system"]
    assert ai.ask_json.call_count == 2


def test_clipped_text_never_sent(monkeypatch):
    from selenium.webdriver.support.ui import WebDriverWait
    monkeypatch.setattr("modules.panel.WebDriverWait",
                        lambda driver, *a, **kw: WebDriverWait(driver, 0))
    for save in (True, False):
        panel = dict(q="Explain OCR?", labels=[], multi=False, input=Mock(),
                     hasSend=save, send=Mock() if save else None)
        driver = Mock()
        driver.execute_script.return_value = dict(panel, value="OCR reads sca")
        answerer = Mock()
        answerer.answer.return_value = "OCR reads scanned text."
        assert not respond(driver, panel, answerer, "", Mock())
        panel["input"].send_keys.assert_not_called()
        if save:
            panel["send"].click.assert_not_called()


def test_profile_answer_never_shortened():
    cfg = config.load("missing.json")
    cfg["profile"]["current_city"] = "Mumbai"
    panel = dict(q="Current city?", labels=[], multi=False, input=Mock(), maxChars=4)
    ai, type_text = Mock(), Mock()
    assert not respond(Mock(), panel, Answerer(cfg, ai), "", type_text)
    type_text.assert_not_called()
    ai.ask_json.assert_not_called()
