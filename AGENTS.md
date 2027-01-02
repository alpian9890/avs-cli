# Repository instructions

## Development and build boundary

- Use this local workspace for source edits and source-level tests only.
- Never compile or package executables locally. Do not run Nuitka, PyInstaller,
  Docker/QEMU builds, or a local invocation of the release build script.
- Build Linux AMD64 and ARM64 single-file executables only in GitHub Actions.
  Use one native runner per architecture and produce `avs-linux-amd64` and
  `avs-linux-arm64`.
- Keep a GitHub Actions environment guard in the build script. Writing CI and
  build configuration locally is allowed; executing binary builds locally is not.
- Do not push commits, dispatch workflows, or publish releases unless the user
  has authorized that external action.

## Project scope and structure

Follow the architecture and checkpoints under `docs/`. Keep CLI prompts and
output separate from services, parsers, transport, and file stores. The public
command is `avs`; the Python package is `aviso`. Use Python 3.12+ and minimize
runtime dependencies.

Source checks may run with `PYTHONPATH=src python3 -B -m unittest discover -s tests -v`
and `PYTHONPATH=src python3 -B -m aviso --help`. Use fake home/bin directories for
installation tests. Never install or uninstall the real system binary during tests.

## Installer contract

- Detect the effective UID and record the actual installer username/UID.
- Root installs to `/usr/local/bin/avs`; other users to `$HOME/.local/bin/avs`.
- Store configuration and account data under the selected user's `$HOME/.aviso`.
- Copy the original distributable executable, including when running Nuitka
  onefile; never install a Python interpreter or its extracted temporary payload.
- Source execution may preview installation with `--dry-run`; a real self-install
  requires a packaged binary. Preserve existing account data and configuration.
- Confirm uninstall unless `--yes`; verify an optional backup before deleting.

## Credentials and workspace hygiene

Keep configuration at `$HOME/.aviso/config.toml`, credentials in environment or
the protected `env` file, and cookies/state outside the repository. Directories
containing account data use mode `0700`; sensitive/configuration files use `0600`.
Never print credentials, OTPs, cookies, tokens, or raw authenticated responses.
Never commit or package local launchers such as `cdx.sh`, runtime state, backups,
or secrets. Preserve unrelated user changes.

Use the Context7 workflow from the user's instructions for current library,
CLI, API, and GitHub Actions documentation. Run library resolution before docs
and use at most three Context7 commands per question.
