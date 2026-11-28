# Building the Windows review application

The workflow `.github/workflows/windows-review.yml` uses the existing public
repository and GitHub's standard Windows runners. It builds with Python 3.14.6,
Node 25.6.0 and the unchanged application dependency lock. Packaging tools are
pinned separately in `requirements-build.txt`.

No normal application launcher, simulation, forecasting, database schema or
interface implementation is replaced. `windows_launcher.py` is a separate entry
point that loads the existing backend and compiled frontend, binds only to
loopback, and stores review data separately. A first-run sample database is built
with the existing generation service and only promoted after successful creation.
An existing review database is never overwritten or automatically reseeded.

The one-file executable contains the Python interpreter, compiled dependencies,
migrations, interface, artwork and third-party license notices. The source tree's
`data/`, user databases, archives, credentials and development environment are not
build inputs. Closing the launcher stops the server; closing only the browser
does not.

## Workflow gates

1. Compile the actual frontend, then build on Windows with PyInstaller.
2. Transfer that executable to a second Windows job. Install no Python application
   dependencies there. Run outside the checkout with Python/Node paths removed
   from the child process environment; require frozen mode and bundled native
   library paths.
3. Exercise initialization, real forecast fitting, run lifecycle, active-run
   workspace blocking, results, staffing, history, two restarts, archive/restore,
   duplicate opening and occupied-port fallback. Also run a Chromium workflow
   against the actual executable without mocked API responses.
4. Verify the artifact's SHA-256 and source revision, then publish that same file
   with the verification report as a GitHub review prerelease.

Any build, API, browser or checksum failure prevents publication. Workflow
artifacts expire after one day; the published release is the retained download.
No hosted server or third-party hosting account is created.

The remaining owner check is the public download's normal double-click launch,
default-browser opening and local Windows security-policy behavior. CI cannot
establish compatibility with every Windows configuration. Source checks and a
Linux frozen build are preflight evidence, not substitutes for the Windows gate.

## Reproduce in an isolated Windows checkout

Use a separate build environment, not the owner's running application environment:

```powershell
python -m pip install --require-hashes -r requirements.lock.txt
python -m pip install -r packaging/requirements-build.txt
python packaging/build_review.py
python packaging/verify_review.py --exe build/review/GhostShift.exe --output build/review-verification --browser-script packaging/verify_browser.mjs
```

Browser verification also needs Chromium installed with the supplied frontend's
Playwright tool. The automated workflow performs that setup. A failed
verification leaves logs, screenshots and a JSON report for diagnosis.
