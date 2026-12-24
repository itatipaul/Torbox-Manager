"""Application action layer, kept free of GTK widget imports."""
from __future__ import annotations
from dataclasses import dataclass
from .api import TorBoxClient, TorBoxError
from .models import AddResult, Download, DownloadKind, StatusGroup
from .validation import AddItem, ItemKind, parse_text, read_upload


@dataclass(frozen=True)
class AddOptions:
    as_queued: bool = False
    only_if_cached: bool = False
    name: str | None = None
    seed: int | None = None
    password: str | None = None


@dataclass
class AddOutcome:
    label: str
    ok: bool
    message: str
    source: str = ""            # what the user supplied, so failed lines can be retried
    result: AddResult | None = None


def describe_result(result: AddResult) -> str:
    name = f"‘{result.name}’ " if result.name else ""
    if result.queued: return f"{name}added to the queue"
    if result.cached: return f"{name}is cached and available instantly"
    return f"{name}added".strip().capitalize() if not name else f"{name}added"


class ActionService:
    def __init__(self, client: TorBoxClient): self.client = client
    def control(self, download: Download, operation: str):
        return self.client.control_download(download.kind, download.id, operation)
    def set_airlocked(self, download: Download, airlocked: bool):
        return self.client.set_download_airlocked(download.kind, download.id, airlocked)
    def rename(self, download: Download, name: str):
        return self.client.rename_download(download.kind, download.id, name)
    def set_tags(self, download: Download, tags: list[str]):
        return self.client.set_download_tags(download.kind, download.id, tags)
    def download_link(self, download: Download, file_id: int | None = None, zip_link: bool = False,
                      allow_key_in_url: bool | None = None) -> str:
        if not download.is_ready: raise ValueError("This item is not complete or cached yet.")
        return self.client.request_download_link(download.kind, download.id, file_id=file_id, zip_link=zip_link,
                                                 allow_key_in_url=allow_key_in_url)

    # ---- adding ---------------------------------------------------------------------
    def add_item(self, item: AddItem, options: AddOptions = AddOptions()) -> AddResult:
        common = {"as_queued": options.as_queued, "only_if_cached": options.only_if_cached}
        if options.name: common["name"] = options.name
        if item.kind == ItemKind.MAGNET:
            return self.client.add_magnet(item.value, **common, **({"seed": options.seed} if options.seed is not None else {}))
        if item.kind == ItemKind.NZB_LINK:
            return self.client.add_nzb_link(item.value, **common, **({"password": options.password} if options.password else {}))
        if item.kind == ItemKind.WEB_LINK:
            return self.client.add_web_link(item.value, **common, **({"password": options.password} if options.password else {}))
        kind, filename, data = read_upload(item.value)
        if kind == ItemKind.TORRENT_FILE:
            return self.client.add_torrent_file(filename, data, **common, **({"seed": options.seed} if options.seed is not None else {}))
        return self.client.add_nzb_file(filename, data, **common, **({"password": options.password} if options.password else {}))

    def add_items(self, items: list[AddItem], options: AddOptions = AddOptions()) -> list[AddOutcome]:
        """Add each item in turn. One bad item never stops the others; a rejected API key does."""
        outcomes: list[AddOutcome] = []
        for item in items:
            try:
                result = self.add_item(item, options)
                outcomes.append(AddOutcome(item.label, True, describe_result(result), item.source, result))
            except TorBoxError as exc:
                if exc.auth_error: raise
                outcomes.append(AddOutcome(item.label, False, str(exc), item.source))
            except ValueError as exc:
                outcomes.append(AddOutcome(item.label, False, str(exc), item.source))
        return outcomes

    def add_text(self, text: str, options: AddOptions = AddOptions()) -> list[AddOutcome]:
        items, errors = parse_text(text)
        failed = [AddOutcome(line[:70], False, message, line) for line, message in errors]
        return failed + self.add_items(items, options)


def supported_controls(download: Download) -> tuple[str, ...]:
    """Return only controls documented for a resource kind and current state."""
    if download.kind == DownloadKind.WEB: return ("delete",)
    if download.status_group in (StatusGroup.DOWNLOADING, StatusGroup.SEEDING):
        return ("pause", "delete", "reannounce") if download.kind == DownloadKind.TORRENT else ("pause", "delete")
    if download.status_group == StatusGroup.INACTIVE:
        return ("resume", "delete", "reannounce") if download.kind == DownloadKind.TORRENT else ("resume", "delete")
    if download.status_group == StatusGroup.QUEUED: return ("delete",)
    if download.kind == DownloadKind.TORRENT: return ("reannounce", "delete")
    return ("delete",)
