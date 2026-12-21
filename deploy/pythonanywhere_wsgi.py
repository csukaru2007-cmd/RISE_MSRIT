# PythonAnywhere WSGI file for the RISE online test copy.
# Copy everything below into the WSGI file PythonAnywhere shows on the Web tab.
#
# The website starts EMPTY, exactly like the real app on the coordinator's laptop:
# no data filled in. A yellow bar at the top has "Reset (empty everything)" for after testing. Testers download the templates (or the FAKE
# files in sample_data/) and upload them. There is no login, so anyone with the link
# sees what was uploaded: never upload real student data here.
import os
import sys

USERNAME = "whitehat2007"
PROJECT = f"/home/{USERNAME}/RISE_MSRIT"

# Kept outside the code folder. A new folder name, so an older demo copy's data is not reused.
os.environ["RISE_DATA_DIR"] = f"/home/{USERNAME}/rise_online_data"
os.environ["RISE_TEST_SITE"] = "1"   # yellow "Test website · Reset" bar at the top (starts empty)

if PROJECT not in sys.path:
    sys.path.insert(0, PROJECT)

from rise import create_app  # noqa: E402

application = create_app()
