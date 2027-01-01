# RISE on the lab PC (for teachers on the college network)

This runs the **whole of RISE on one lab PC** (CYBERLAB-CM02). There is one database, so nothing needs syncing:

* the **coordinator** opens the link, signs in with the coordinator password, and gets all of RISE;
* **teachers** open the same link, pick their name, use the common PIN once, then their own PIN,
  and see only their own classes: Today, My timetable, My week.

RISE.exe on a laptop is unchanged: no password, works offline.

> **IT rule:** we do **not** change any network setting on this PC (IP, DNS, adapters, firewall).
> If Windows asks "Allow access?" for Python, press **Cancel** and ask IT to allow it (step 5).

## What you need

* Windows 11 with Python 3.13 (already on CYBERLAB-CM02).
* Internet on the PC for step 2 only (to install the 4 Python packages).
* About 100 MB of disk space.

## 1. Put RISE in `C:\RISE\app`

1. On GitHub open the RISE repository, press **Code > Download ZIP**.
2. Make the folder `C:\RISE` and extract the ZIP into it.
3. Rename the extracted folder (e.g. `RISE_MSRIT-main`) to `app`, so that `C:\RISE\app\run.py` exists.

## 2. Install the Python packages (once)

Open **Command Prompt as administrator** and type:

```
py -3.13 -m venv C:\RISE\venv
C:\RISE\venv\Scripts\python.exe -m pip install -r C:\RISE\app\requirements.txt
```

## 3. First start and the coordinator password

1. Double-click `C:\RISE\app\packaging\lab_pc\start_rise_server.bat`. A black window stays open: that is RISE running.
2. On **this PC**, open **http://localhost:8080** in a browser.
3. Choose the **coordinator password** (8 or more characters). It can only be set from the lab PC itself, so nobody
   on the network can set it before you. (Forgot it? In a Command Prompt in `C:\RISE\app`:
   `set RISE_DATA_DIR=C:\RISE\data` then `C:\RISE\venv\Scripts\python.exe run.py --set-password`.) You can change it later in **Settings > Coordinator password**.
4. **Settings > Faculty site**: choose the **common PIN** (4 to 8 digits). Upload the files as usual.

## 4. Try it from a phone on college Wi-Fi

Open **http://172.1.44.24:8080** on a phone connected to the college Wi-Fi.

* Works: great, skip step 5.
* Does not open: the Windows firewall or the Wi-Fi network is blocking port 8080. Go to step 5.

## 5. Ask IT (only if step 4 did not work)

> "Please allow **incoming TCP port 8080** on CYBERLAB-CM02 (172.1.44.24) for
> `C:\RISE\venv\Scripts\python.exe`, only from the college network (not from the internet).
> Also: can phones on the college Wi-Fi reach 172.1.44.24?"

## 6. Start RISE by itself whenever the PC is switched on

Close the black window from step 3. Then right-click `C:\RISE\app\packaging\lab_pc\install_autostart.bat` >
**Run as administrator**. RISE now starts when Windows starts, even before anyone logs in, and starts again by
itself if it ever stops. To undo: `remove_autostart.bat` (as administrator).

The PC is switched off at night, so teachers can mark attendance only while it is on. Classes they could not
mark show as **Not marked yet** (red) the next time, for them and for the coordinator.

## 7. Daily backup outside the PC

RISE does not run all day, so there is no fixed backup time: the **first time anyone opens RISE each day** it
saves `RISE_daily_YYYY-MM-DD.rise` and keeps the last 30. By default it goes to `C:\RISE\backups`, which is lost
if the PC is formatted. Keep a second copy **outside** the PC: open `start_rise_server.bat` in Notepad and change
the `RISE_BACKUP_DIR` line to two folders separated by `;`, for example

```
set RISE_BACKUP_DIR=%RISE_HOME%\backups;C:\Users\ADMIN\OneDrive\RISE_backups
```

(a OneDrive folder is copied to the cloud; a pen drive such as `E:\RISE_backups` also works). Settings > Backup
shows the last daily backup and warns if a folder could not be written. Also press **Download backup** once a week
and keep the file on the coordinator's laptop. **Restore from backup** puts everything back (the lab PC's password
and common PIN stay).

## 8. Keep the folder private

Real student data lives in `C:\RISE\data`. If students have their **own** Windows login (not ADMIN), they cannot
open another user's files only if the folder is limited. As administrator:

```
icacls C:\RISE /inheritance:r /grant:r "Administrators:(OI)(CI)F" "SYSTEM:(OI)(CI)F"
```

If students use the **ADMIN** login too, Windows cannot lock the folder from them: keep the PC locked
(Windows key + L) when you leave, and ask IT whether students can get a separate account.

## 9. Update RISE later

1. Run `remove_autostart.bat` as administrator (this stops RISE).
2. Replace `C:\RISE\app` with the new ZIP (keep the name `app`). `C:\RISE\data` is not touched.
3. Run the `pip install` line from step 2 again, then `install_autostart.bat` as administrator.

## Security in short

* Coordinator password and teacher PINs are stored only as hashes (never as plain text), except the common PIN,
  which the coordinator needs to see to send it.
* 5 wrong tries lock that name for 15 minutes. Anyone is signed out after 30 minutes without use.
* Teachers see names, USNs and attendance of their own remedial classes only. Never marks, never other classes.
* Saved attendance is locked for teachers: a change is a request the coordinator approves or rejects.
* Reachable only on the college network (plain http, no internet access to it).
