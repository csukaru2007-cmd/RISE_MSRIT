# PythonAnywhere WSGI file for the RISE online DEMO (fake data only).
# Copy everything below into the WSGI file PythonAnywhere shows on the Web tab.
import os
import sys

USERNAME = "whitehat2007"
PROJECT = f"/home/{USERNAME}/RISE_MSRIT"

os.environ["RISE_DEMO"] = "1"                                  # demo banner + fake sample data
os.environ["RISE_DATA_DIR"] = f"/home/{USERNAME}/rise_demo_data"  # outside the code folder

if PROJECT not in sys.path:
    sys.path.insert(0, PROJECT)

from rise import create_app  # noqa: E402

application = create_app()
