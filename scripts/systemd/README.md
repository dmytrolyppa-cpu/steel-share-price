# Daily refresh with a systemd user timer

The refresh (`scripts/refresh_daily.sh`) is a fixed script, so it runs from a systemd user timer on the laptop rather than from a scheduled Claude session. The timer replaced the scheduled task "Steel data daily refresh" on 2026-12-04.

- Runs Monday to Friday at 23:37 in the laptop's time zone (check with `timedatectl`; it should say Europe/Madrid).
- `Persistent=true`: if the laptop was asleep or off at 23:37, the run starts once when it is back. Branch names use that day's date.
- The script still stops if the working tree is not clean, and merges only if `check_data` passes.

## Install (once)

```bash
mkdir -p ~/.config/systemd/user
cp scripts/systemd/steel-refresh.service scripts/systemd/steel-refresh.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now steel-refresh.timer
systemctl --user list-timers steel-refresh.timer     # shows the next run
```

Optional: `loginctl enable-linger "$USER"` lets the timer run when you are not logged in to the desktop.

The service runs `bash -lc`, a login shell, so `gh` and git find the same PATH and credentials as your terminal. If `git remote -v` shows an SSH URL whose key has a passphrase, the push will fail without your SSH agent; switch the remote to HTTPS (`gh auth setup-git` makes git use gh's login).

## Check a run

```bash
journalctl --user -u steel-refresh.service --since today     # the run's output
systemctl --user status steel-refresh.service
```

Look for `Merged refresh for <date>`, `No new data`, a `STOP:` line or `PR left open`.

## Run by hand, pause, remove

```bash
systemctl --user start steel-refresh.service        # run now (a real refresh)
systemctl --user disable --now steel-refresh.timer  # pause
rm ~/.config/systemd/user/steel-refresh.*; systemctl --user daemon-reload   # remove
```

After editing the unit files in the repo, copy them again and run `systemctl --user daemon-reload`.
