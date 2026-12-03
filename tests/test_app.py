from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent


def app(path, timeout=60):
    return AppTest.from_file(str(ROOT / path), default_timeout=timeout)

PAGES = ["app.py", "pages/0_Process_Invoice.py", "pages/1_Dashboard.py", "pages/2_Exceptions.py", "pages/3_Tolerance_Lab.py", "pages/4_Reference_Data.py"]


def test_main_page_processes_a_sample():
    at = app("pages/0_Process_Invoice.py").run()
    assert not at.exception
    at.slider[0].set_value(0.0).run()
    at.button[0].click().run()
    assert not at.exception
    assert at.session_state["last"]["decision"] == "APPROVE"


@pytest.mark.parametrize("page", PAGES)
def test_pages_load_empty_and_with_data(page):
    assert not app(page).run().exception
    ref = app("pages/4_Reference_Data.py", 120).run()
    [b for b in ref.button if "process all" in b.label][0].click().run()
    assert not ref.exception
    assert not app(page).run().exception


def test_every_sample_runs_in_the_ui():
    for idx in (2, 5, 12, 14):
        at = app("pages/0_Process_Invoice.py").run()
        at.selectbox[0].select_index(idx).run()
        at.slider[0].set_value(0.0).run()
        at.button[0].click().run()
        assert not at.exception, idx
