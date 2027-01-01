# Online test copy on PythonAnywhere

Result: **https://whitehat2007.pythonanywhere.com**: the same RISE as on the lab PC, **starting empty**.

* The **coordinator** signs in with the coordinator password and gets the whole of RISE.
* **Teachers** open the same link, pick their name, use the common PIN once, then their own PIN.
* A yellow bar at the top has **Reset (empty everything)**. Only the signed-in coordinator can use it; the
  password and common PIN stay.
* A backup is saved the first time the site is opened each day (the last 30 are kept).

> You never need to give anyone your PythonAnywhere password, and never send the coordinator password to anyone.

Everything is done in the browser after logging in to [pythonanywhere.com](https://www.pythonanywhere.com)
as **whitehat2007**.

## A. You already have the older test copy (the usual case)

### A1. Get the new code (Bash console)

**Consoles** tab → **Bash**. Paste these lines one by one.

To test the **review version** (teachers' site, before it goes into main):

```bash
cd ~/RISE_MSRIT
git fetch origin claude/faculty-site
git checkout claude/faculty-site
git pull
source ~/.virtualenvs/rise/bin/activate && pip install -r requirements.txt
```

(After it is in main, use `git checkout main && git pull` instead.)

### A2. Update the WSGI file (Web tab)

Click the **WSGI configuration file** link, **delete everything** and paste the contents of
[`deploy/pythonanywhere_wsgi.py`](../deploy/pythonanywhere_wsgi.py). The new line is:

```python
os.environ["RISE_SERVER"] = "1"
```

**Save**.

### A3. Choose the coordinator password (Bash console)

For safety the password cannot be chosen on the website itself. In the Bash console:

```bash
cd ~/RISE_MSRIT && source ~/.virtualenvs/rise/bin/activate
RISE_DATA_DIR=~/rise_online_data RISE_SERVER=1 python run.py --set-password
```

Type the password twice (nothing shows while you type). The same line resets it if it is ever forgotten.

### A4. Reload and try

1. **Web** tab → green **Reload** button.
2. Open **https://whitehat2007.pythonanywhere.com** → **Coordinator sign in** → your password.
3. Press **Reset (empty everything)** in the yellow bar so it starts empty.
4. **Settings > Faculty site**: choose the **common PIN**. Send the teachers the link shown there and the PIN.
5. Upload the files on **Uploads** as usual.

## B. Setting it up for the first time

1. **Bash** console:

   ```bash
   git clone https://github.com/csukaru2007-cmd/RISE_MSRIT.git
   cd RISE_MSRIT
   python3.12 -m venv ~/.virtualenvs/rise
   source ~/.virtualenvs/rise/bin/activate
   pip install -r requirements.txt
   ```

2. **Web** tab → **Add a new web app** → **Manual configuration** → **Python 3.12**.
   * **Virtualenv:** `/home/whitehat2007/.virtualenvs/rise`
   * **Static files:** URL `/static/`, directory `/home/whitehat2007/RISE_MSRIT/rise/static`
   * **WSGI configuration file:** delete everything, paste [`deploy/pythonanywhere_wsgi.py`](../deploy/pythonanywhere_wsgi.py), Save.
3. Do **A3** and **A4**.

## Backups: so nothing is ever lost

RISE does not run all day, so there is no fixed backup time. Instead:

1. **Automatic:** the first time anyone opens RISE on a day, it saves `RISE_daily_<date>.rise` (the last 30 are
   kept). Here they are in `~/rise_online_data/backups` (Files tab). On the lab PC, the folder is set in
   `start_rise_server.bat`, and it can be two folders at once, e.g. the PC and a OneDrive folder.
2. **Once a week, by hand:** Settings → **Download backup**, and keep the file on the coordinator's laptop or
   Google Drive. Then even if the server is lost, nothing is lost.
3. **Restore:** Settings → **Restore from backup** with any of these files. The password and common PIN stay.

Moving from PythonAnywhere to the lab PC later: Download backup here, then Restore it on the lab PC.

## Good to know

- Free PythonAnywhere apps must be renewed: the Web tab shows **“Run until 3 months from today”**. Press it once every 3 months.
- This site is on the internet, protected by the password and PINs. 5 wrong tries lock a name for 15 minutes.
- If the page shows “Something went wrong”, open the **error log** link on the Web tab: the last lines say what failed.
