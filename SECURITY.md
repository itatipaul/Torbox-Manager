# Security policy

## Supported versions

Security fixes are applied to the latest public release. Please upgrade before reporting an issue against an older version.

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability. Contact the maintainer privately through the contact method listed on the GitHub profile/repository, and include:

- affected version and Linux distribution;
- steps to reproduce and expected impact;
- sanitized logs or screenshots, if useful.

Never include your TorBox API key, session tokens, signed download URLs, passwords, or private account data. If you accidentally publish a credential, revoke it with TorBox immediately; deleting the text from a commit does not make the credential safe.

## Credential handling

TorBox API keys grant account access. Keep them out of source code, issue reports, screenshots, shell history, environment dumps, and public logs. Use the app's supported credential storage. Review logs before sharing diagnostics.
