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
