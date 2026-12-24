# Contributing

Thanks for helping improve TorBox Manager. This is an independent, community-developed Linux desktop client for TorBox.

## Before opening an issue

1. Check existing issues and the README's known limitations.
2. Include the app version, distribution/version, desktop environment, and relevant steps to reproduce.
3. Use the built-in sanitized diagnostics where possible.
4. Remove API keys, session tokens, signed URLs, email addresses, and other private account information.

## Development setup

Requirements: Python 3.11+, GTK 4, libadwaita, PyGObject, and the cairo bridge. On Debian/Ubuntu-family systems, install the GTK/Python GI development/runtime packages first, then:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
python -m torbox_manager --demo
```

The demo mode uses fake data and should not contact TorBox.

## Tests

```sh
python -m compileall -q torbox_manager tests
python -m unittest discover -s tests -v
```

For GTK smoke tests, install Xvfb and run:

```sh
xvfb-run -a python tests/ui_smoke.py
```

Tests should be offline by default. Do not add tests that require a real TorBox account or embed credentials.

## Pull requests

- Keep changes focused and explain the user-visible behavior.
- Add regression tests for bug fixes and tests for new behavior.
- Do not log credentials, signed CDN URLs, or raw authenticated request URLs.
- Avoid undocumented TorBox API assumptions. Link the official endpoint documentation in code comments or `docs/API_NOTES.md`.
- Do not change account data or perform destructive API calls in tests.
- Update README and CHANGELOG when behavior or supported platforms change.
- Run the test commands above and report any skipped tests or environment limitations.

By submitting a contribution, you agree that it is provided under the repository's GPL-3.0 license. You retain copyright in your contribution.
