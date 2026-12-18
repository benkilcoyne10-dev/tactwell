# Before publishing 0.1.5

Do each step on the release build. Cut or change any line whose step fails. Fill in {DATE}.

- [ ] On a clean Windows Sandbox, run the release download once and confirm setup needs no other step.
- [ ] Leave two app tabs open, install the update, and confirm both tabs show the new version.
- [ ] Open the app in the browser used before the update and confirm it gets the update.
- [ ] Install 0.1.4, update to 0.1.5, and confirm the install count question shows once and only once.
- [ ] Go offline, ask for a tool that was not offered, and confirm it does not run.
- [ ] Go offline, ask for something a tool refuses, and confirm the reply says it was refused.
- [ ] With a local model, ask for a reminder with no time and confirm it asks when.
- [ ] Run the uninstall script from PowerShell and confirm the exit code matches the script's (0 on success).
- [ ] Run the new feedback and install count tests and confirm they pass.
