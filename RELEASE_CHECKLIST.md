# Public beta release checklist

This repository snapshot is a public-beta preparation build, not a claim that every TorBox dashboard feature is implemented or that live-account behavior has been fully verified.

## Before publishing

- [ ] Confirm the copyright holder(s) and year in `LICENSE` and source headers.
- [ ] Review the full source and Git history for API keys, session tokens, signed URLs, personal data, local paths, and test credentials.
- [ ] Revoke any credential that has ever been pasted into a public issue, chat, screenshot, or repository.
- [ ] Confirm third-party dependency licenses and bundled assets permit redistribution.
- [ ] Run the full offline test suite on a supported Linux desktop.
- [ ] Run GTK smoke tests in Xvfb and launch manually in a real desktop session.
- [ ] Test device-code sign-in, library refresh, add/pause/resume/delete, transfers, AirLock, referral copy, WebDAV, and each advertised integration with a disposable/test account where possible.
- [ ] Build and install the `.deb` on a clean Debian/Ubuntu-family VM.
- [ ] Build and launch the AppImage on the oldest intended supported distribution.
- [ ] Publish checksums and attach source plus binary artifacts to a tagged GitHub Release.
- [ ] Enable secret scanning and push protection; protect `main` and require CI checks for pull requests.

## Known feature gaps to disclose

- Transaction history is not yet surfaced in the GTK UI, although TorBox documents a transactions API endpoint.
- Referral-link copying is already present on the Account page; richer referral statistics/rewards should only be shown when the API actually returns them.
- API-key regeneration is not a normal API-key-only action: TorBox's documented refresh endpoint requires a temporary website `session_token`. Do not request the user's TorBox password or scrape browser storage. For now, direct users to the official TorBox settings page to refresh their key.
- No self-updater; no native Arr download-client plugin; no TorBox-specific Prowlarr indexer; no WebDAV write/delete support.
- Live TorBox account, third-party integrations, notifications, WebDAV mount, packaging, and GTK appearance require real-environment verification.

## Suggested GitHub repository settings

- Visibility: Public.
- License: GPL-3.0 (include the complete `LICENSE` file).
- Enable Issues and Discussions if maintainers can support them.
- Enable secret scanning and push protection where available.
- Enable private vulnerability reporting; use `SECURITY.md` for disclosure instructions.
- Protect `main`; require CI to pass before merging.
- Add repository topics: `torbox`, `linux`, `gtk4`, `libadwaita`, `python`, `download-manager`, `open-source`.
