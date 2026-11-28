# GhostShift

A haunted warehouse simulator built for Kiroween 2026. Plan a 5,000-package shift, watch packages move through inspection and correction, and compare targets and forecasts with simulated results.

## Windows review download

The Windows packaging workflow builds a self-contained `GhostShift.exe`, verifies
it on a separate Windows runner, and publishes a review prerelease only after the
executable and browser workflow pass. Downloads, checksums and verification reports
appear under [GitHub Releases](https://github.com/ARenvision/GhostShift/releases)
when that workflow succeeds. See [the review guide](packaging/REVIEW_GUIDE.md).

The packaged app includes Python and its dependencies. It opens the interface in
your browser and keeps a local launcher window running. It uses its own
`%LOCALAPPDATA%\GhostShiftReview` database, including six clearly labeled sample
simulation runs on first launch, rather than the developer's database. It is a
Windows download, not an online browser-only app. The owner must still confirm the
public download launches normally on their Windows computer before final judge
readiness is recorded.

## Features

- Warehouse view with planning, live playback, pause/resume and completion.
- Eight package-error categories, correction queues, interruptions and shift progress.
- Saved plans, Baseline and experimental Neural forecasts.
- Results, staffing analysis and chronological run history.
- Start fresh / Restore controls with confirmation and workspace archives.

## Local Windows setup

The development environment uses Python 3.14 and Node.js 25. The frontend package requires Node.js 25.x. Git, Python and Node/npm must be available on PATH.

From the cloned repository root in PowerShell:

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock.txt
Set-Location frontend
npm.cmd ci
npm.cmd run build
Set-Location ..
.\.venv\Scripts\python.exe app.py
~~~

Open http://127.0.0.1:8765/ in a browser. Keep the server terminal open while using the application. Stop it with Ctrl+C. The launcher uses the project's virtual environment.

The repository includes dependency definitions and lockfiles; installed dependencies, compiled frontend output, local databases and archives are excluded. This setup sequence documents the supplied project structure; deployment to a hosting service is a separate step.

## First shift

Open Warehouse and choose **Plan a shift**. A new installation has no completed-run history: use entered targets if forecast options are unavailable, create the plan, save targets and start the shift. Demo playback accelerates the simulation. When the shift completes, open Results and History.

Baseline needs comparable completed history. Neural needs the configured minimum history plus a successful model fit; meeting the run count alone does not guarantee availability. Forecasts and staffing figures describe the simulation and are not validated predictions for a real warehouse.

Start fresh archives the current workspace before resetting it. Restore replaces the current workspace with a selected archive after confirmation. Running or paused shifts must finish or be cancelled before a workspace switch. Clearing completed runs separately is not implemented.

## Project structure

- app.py: local launcher.
- backend/: Python API, simulation, persistence, forecasting and backend tests.
- frontend/: React/TypeScript interface, assets and frontend tests.
- scripts/: project utilities.
- docs/: design and handoff documentation.
- .kiro/: actual requirements, design, tasks, steering and hook configurations used in development.

## Development and Kiro

Kiro was used for the specification, implementation and verification workflow. Final interface fixes were also made with ChatGPT/Codex. The repository preserves the actual Kiro artifacts. Test files are included; this README does not claim a fresh full-suite pass on this revision.

## License

Original project code is licensed under the MIT License; see LICENSE. Third-party dependencies retain their respective licenses.
