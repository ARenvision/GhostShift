---
inclusion: always
---

# Launch and commands

- Normal launch is `python app.py`. It hands off to the project venv interpreter when needed.
- Install, test, and hook commands call `.venv\Scripts\python.exe` directly, for example `.venv\Scripts\python.exe -m pytest backend/tests -q`.
- The server listens on port 8765.
- The frontend is built at setup time, not at launch. A missing build is reported with a clear message.
- Command runner tips: on Windows, redirect long or noisy command output to a log file (for example under `docs/`) and read the file, instead of relying on captured console output.
