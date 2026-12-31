"""Shared helpers for the tests that open the whole app."""

import os

from streamlit.testing.v1 import AppTest

# The app loads .env, which may hold your real online database. An empty value here stops tests from using it.
os.environ["DATABASE_URL"] = ""


def open_app(layout="Table", long_shots=True, view=None):
    app = AppTest.from_file("../app.py", default_timeout=30)
    app.session_state["layout"] = layout
    app.session_state["long_shots"] = long_shots
    if view:
        app.session_state["view"] = view
    return app.run()


def click(app, label):
    """Click the first button with this label."""
    next(button for button in app.button if button.label == label).click().run()
