import logging
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest


class LiveReadinessStatusTests(unittest.TestCase):
    def test_clearing_text_inputs_updates_readiness_without_form_submission(self):
        logging.getLogger("streamlit.runtime.scriptrunner_utils.script_run_context").setLevel(logging.ERROR)
        app_path = Path(__file__).resolve().parents[1] / "resume" / "app.py"
        app = AppTest.from_file(str(app_path)).run()

        self.assertFalse(app.exception)
        for text_area in app.text_area:
            text_area.set_value("")
            self.assertFalse(
                text_area.proto.form_id,
                f"{text_area.label} should rerun the app as it changes, not wait for form submission",
            )

        app.run()

        self.assertEqual(app.progress[0].proto.value, 0.0)
        self.assertEqual(app.progress[0].proto.text, "0 / 4개 자료 입력")


if __name__ == "__main__":
    unittest.main()
