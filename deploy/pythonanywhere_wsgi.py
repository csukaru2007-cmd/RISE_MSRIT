# PythonAnywhere WSGI file for the RISE online test copy.
# Copy everything below into the WSGI file PythonAnywhere shows on the Web tab.
#
# The website starts EMPTY, exactly like the real app: no data filled in. It works like the lab PC version:
# the coordinator signs in with a password (set once in a Bash console: python run.py --set-password),
# teachers sign in with their name and a PIN. A yellow bar at the top has "Reset (empty everything)",
# which only the signed-in coordinator can use. A backup is saved the first time it is opened each day.
import os
import sys

USERNAME = "whitehat2007"
PROJECT = f"/home/{USERNAME}/RISE_MSRIT"

# Kept outside the code folder. A new folder name, so an older demo copy's data is not reused.
os.environ["RISE_DATA_DIR"] = f"/home/{USERNAME}/rise_online_data"
os.environ["RISE_TEST_SITE"] = "1"   # yellow "Test website · Reset" bar at the top (starts empty)
os.environ["RISE_SERVER"] = "1"      # sign-in (coordinator password, teacher PINs), teachers' site, daily backup

if PROJECT not in sys.path:
    sys.path.insert(0, PROJECT)

from rise import create_app  # noqa: E402

application = create_app()
