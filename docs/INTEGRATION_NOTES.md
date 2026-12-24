

## Implemented in 0.6.1

The Tools dashboard now provides secure service configuration and read-only connection checks for all five named services. Explicit actions are: Sonarr completed-episode scan for an Arr-visible path, Radarr completed-movie scan for an Arr-visible path, Prowlarr read-only indexer inventory, Plex section refresh by numeric ID, and Jellyfin whole-library refresh. There are no automatic callbacks. API credentials go through Secret Service or private per-service files; profile JSON contains no credentials. Calls use 4/12-second connect/read timeouts, authentication headers and `allow_redirects=False`.

Official Prowlarr OpenAPI verification confirms `GET /api/v1/indexer` exists. Arr command endpoint schemas confirm the API command resource; exact command behavior still depends on the installed version and server path semantics. The offline tests assert paths, headers, request bodies, private file modes, redirect blocking and sanitized failures. GTK and live server validation were not available.
