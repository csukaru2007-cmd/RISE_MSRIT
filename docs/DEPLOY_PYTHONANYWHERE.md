# Online test copy on PythonAnywhere

Result: **https://whitehat2007.pythonanywhere.com** — a copy of RISE that **starts empty, exactly like the
final app**: no data filled in. A yellow bar at the top has a **Reset** button to empty it after testing. Share this link with your teacher and friends for testing.
They download the templates on the Uploads page (or use the **fake** files in `sample_data/`) and upload them.

> There is no login: anyone with the link sees what was uploaded. Never upload real student marks here.
> The real app runs only on the coordinator's laptop.
> You never need to give anyone your PythonAnywhere password.

Takes about 10 minutes. Everything is done in the browser after logging in to
[pythonanywhere.com](https://www.pythonanywhere.com) as **whitehat2007**.

## 1. Get the code (Bash console)

**Consoles** tab → **Bash**. Paste these lines one by one:

```bash
git clone https://github.com/csukaru2007-cmd/RISE_MSRIT.git
cd RISE_MSRIT
python3.12 -m venv ~/.virtualenvs/rise
source ~/.virtualenvs/rise/bin/activate
pip install -r requirements.txt
```

## 2. Make the web app (Web tab)

1. **Web** tab → **Add a new web app** → **Next**.
2. Choose **Manual configuration** (not “Flask”) → **Python 3.12** → **Next**.
3. On the page that opens:
   - **Virtualenv:** type `/home/whitehat2007/.virtualenvs/rise` and press the tick.
   - **Static files:** add URL `/static/` with directory `/home/whitehat2007/RISE_MSRIT/rise/static`.
4. Click the **WSGI configuration file** link (`/var/www/whitehat2007_pythonanywhere_com_wsgi.py`).
   **Delete everything** in it and paste the contents of [`deploy/pythonanywhere_wsgi.py`](../deploy/pythonanywhere_wsgi.py):

```python
import os
import sys

USERNAME = "whitehat2007"
PROJECT = f"/home/{USERNAME}/RISE_MSRIT"

os.environ["RISE_DATA_DIR"] = f"/home/{USERNAME}/rise_online_data"
os.environ["RISE_TEST_SITE"] = "1"

if PROJECT not in sys.path:
    sys.path.insert(0, PROJECT)

from rise import create_app

application = create_app()
```

   Click **Save**.
5. Back on the **Web** tab, press the big green **Reload** button.
6. Open **https://whitehat2007.pythonanywhere.com**. It opens on an empty Home page with “Upload the Excel files” as the next step.

## 3. Updating the website later

After new code is pushed to GitHub, in a **Bash** console:

```bash
cd ~/RISE_MSRIT && git pull
source ~/.virtualenvs/rise/bin/activate && pip install -r requirements.txt
```

Then **Web** tab → **Reload**.

**Already set up the older demo copy?** Open the WSGI file again (Web tab), delete everything and paste the new
[`deploy/pythonanywhere_wsgi.py`](../deploy/pythonanywhere_wsgi.py) (it no longer has the `RISE_DEMO` line and uses
a new data folder, `rise_online_data`), Save, then Reload. The site then starts empty. The old folder
`~/rise_demo_data` can be deleted from the Files tab.

To empty the website again after testing: press **Reset (empty everything)** in the yellow bar at the top,
then **Yes, empty everything**. (The bar only appears on this online copy, never in the laptop app.)

## Good to know

- Free PythonAnywhere apps must be renewed: the Web tab shows **“Run until 3 months from today”**. Press it once every 3 months.
- Everyone who opens the link shares the same data, so one tester's uploads are seen by the others.
- If the page shows “Something went wrong”, open the **error log** link on the Web tab: the last lines say what failed.
