"""Resumable CDN downloader; deliberately independent of GTK and stores no URLs or keys."""
from __future__ import annotations
import ipaddress, json, logging, os, re, tempfile, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor, Future
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlsplit
import requests
from .api import TorBoxError
from .models import DownloadKind

MAX_NAME_BYTES = 200   # Linux limits a file NAME to 255 BYTES (not characters); leave room for ".part" and " (N)"
logger = logging.getLogger(__name__)
_UMASK = os.umask(0); os.umask(_UMASK)   # read once at import (single-threaded) for final file permissions

@dataclass
class Transfer:
    id: str
    kind: str
    download_id: int
    file_id: int | None
    name: str
    folder: str
    destination: str
    expected_size: int = 0
    zip_link: bool = False
    state: str = "queued"
    received: int = 0
    speed: float = 0.0
    eta: int | None = None
    error: str = ""
    total_size: int = 0   # learned from the server's headers; used for the progress bar

class TransferError(Exception): pass
class _Paused(Exception): pass
class _Cancelled(Exception): pass

def _truncate_bytes(name: str, limit: int) -> str:
    """Cut `name` to at most `limit` UTF-8 bytes, keeping a short extension and never splitting a character."""
    if len(name.encode("utf-8")) <= limit: return name
    stem, ext = os.path.splitext(name)
    if len(ext.encode("utf-8")) > 16: stem, ext = name, ""
    budget = max(1, limit - len(ext.encode("utf-8")))
    return stem.encode("utf-8")[:budget].decode("utf-8", errors="ignore") + ext

def sanitize_filename(name: str, fallback: str = "download", max_bytes: int = MAX_NAME_BYTES) -> str:
    """Return one safe basename; never allow a path or traversal component through."""
    name = str(name or "").replace("\\", "_").replace("/", "_")
    name = "".join(ch for ch in name if ord(ch) >= 32 and ord(ch) != 127)
    name = re.sub(r"[<>:\"|?*]", "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if name in {"", ".", ".."}: name = fallback
    name = _truncate_bytes(name, max_bytes).strip(" .")
    return name or fallback

def player_argv(command: str, title: str, url: str) -> list[str]:
    """Build safe arguments for mpv or a generic URL-capable player such as VLC."""
    from .settings import parse_player_command
    executable = parse_player_command(command)
    if not url.startswith(("https://", "http://")): raise ValueError("Unsupported media URL")
    if Path(executable).name.casefold() in {"mpv", "mpv.com"}:
        # mpv only accepts "--option=value" for this option: "--force-media-title <title>" makes it exit at once with
        # "option requires parameter". The "=" form also keeps a title that looks like an option from being parsed as one.
        return [executable, f"--force-media-title={sanitize_filename(title)}", "--", url]
    # VLC and other players do not understand mpv's --force-media-title option.
    return [executable, url]

def player_plan(command: str, title: str, url: str) -> tuple[list[str], str | None]:
    """(argv, text for the player's stdin). mpv is given the URL as a one-entry playlist on stdin, so a signed link
    never shows up in the process list (`ps`) where other local users could read it; other players get it as an argument."""
    argv = player_argv(command, title, url)
    if len(argv) == 4 and argv[2] == "--" and argv[3] == url:           # the mpv form built above
        return [argv[0], argv[1], "--playlist=-"], url + "\n"
    return argv, None

def default_redirect_ok(url: str) -> bool:
    """Only follow CDN redirects to public https hosts: no plain http, credentials, or local/private addresses."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password: return False
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan")): return False
    try: ip = ipaddress.ip_address(host)
    except ValueError: return True
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)

class TransferManager:
    def __init__(self, link_resolver: Callable, on_update: Callable[[Transfer], None] | None = None,
                 max_workers: int = 2, state_path: Path | str | None = None,
                 session: requests.Session | None = None, max_retries: int = 4, *,
                 on_auth_error: Callable[[], None] | None = None,
                 redirect_ok: Callable[[str], bool] = default_redirect_ok, max_redirects: int = 3):
        self.link_resolver = link_resolver
        self.on_update = on_update or (lambda _transfer: None)
        self.on_auth_error = on_auth_error
        self.redirect_ok, self.max_redirects = redirect_ok, max_redirects
        self.max_workers = min(6, max(1, int(max_workers)))
        self.state_path = Path(state_path) if state_path else Path.home() / ".local/state/torbox-manager/transfers.json"
        self.session = session or requests.Session()   # deliberately NOT the API client's session: no API credentials go to the CDN
        self.max_retries = max(1, int(max_retries))
        self.transfers: dict[str, Transfer] = {}
        self._futures: dict[str, Future] = {}
        self._pause: dict[str, threading.Event] = {}
        self._cancel: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._io_lock = threading.Lock()
        self._active_workers = 0
        self._submit_seq: dict[str, int] = {}
        self._speed_at: dict[str, float] = {}
        self._seq_counter = 0
        self._condition = threading.Condition(self._lock)
        self._pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="torbox-download")
    def close(self): self._pool.shutdown(wait=False, cancel_futures=False)
    def configure_concurrency(self, count: int):
        with self._condition:
            self.max_workers = min(6, max(1, int(count)))
            self._condition.notify_all()
    def enqueue(self, kind: DownloadKind | str, download_id: int, file_id: int | None,
                name: str, folder: str | Path, expected_size: int = 0, zip_link: bool = False) -> Transfer:
        kind = DownloadKind(kind)
        root = Path(folder).expanduser().resolve()
        if not root.is_dir(): raise TransferError("Choose an existing download folder.")
        safe = sanitize_filename(name, "download.zip" if zip_link else "download")
        with self._lock:
            reserved = {t.destination for t in self.transfers.values() if t.state not in ("complete", "cancelled")}
            destination = self._choose_destination(root, safe, reserved)
            transfer = Transfer(str(uuid.uuid4()), kind.value, int(download_id), int(file_id) if file_id is not None else None,
                                safe, str(root), str(destination), max(0, int(expected_size)), bool(zip_link))
            self.transfers[transfer.id] = transfer
            self._pause[transfer.id] = threading.Event(); self._cancel[transfer.id] = threading.Event()
        self._emit(transfer)
        with self._lock: self._submit(transfer.id)
        return transfer
    def _choose_destination(self, folder: Path, name: str, reserved: set[str]) -> Path:
        stem, suffix = os.path.splitext(name)
        try:
            for i in range(10000):
                candidate_name = name if i == 0 else f"{stem} ({i}){suffix}"
                candidate = folder / candidate_name
                if str(candidate) not in reserved and not candidate.exists() and not Path(str(candidate) + ".part").exists():
                    if candidate.resolve().parent != folder: raise TransferError("Unsafe destination path.")
                    return candidate
        except OSError:
            raise TransferError("That file name can't be used in the chosen folder.") from None
        raise TransferError("Could not choose a free filename in the selected folder.")
    def _submit(self, ident: str):
        if self._futures.get(ident) and not self._futures[ident].done(): return
        transfer = self.transfers[ident]
        transfer.state, transfer.error = "queued", ""
        self._seq_counter += 1; self._submit_seq[ident] = self._seq_counter
        self._futures[ident] = self._pool.submit(self._run, ident)
    def queue_status(self, ident: str) -> tuple[int, int, int] | None:
        """(position in line, active downloads, download limit) while a transfer is really waiting
        for a free slot; None when it isn't queued or a slot is free and it is about to start."""
        with self._lock:
            t = self.transfers.get(ident)
            if t is None or t.state != "queued" or self._active_workers < self.max_workers: return None
            mine = self._submit_seq.get(ident, 0)
            ahead = sum(1 for i, o in self.transfers.items()
                        if i != ident and o.state == "queued" and self._submit_seq.get(i, 0) < mine)
            return ahead + 1, self._active_workers, self.max_workers
    def list(self) -> list[Transfer]:
        with self._lock: return list(self.transfers.values())
    def expire_stale_speeds(self, max_age: float = 3.0) -> None:
        """A stalled connection sends no data, so its last measured speed must be cleared here."""
        now = time.monotonic()
        for t in self.list():
            if t.speed and now - self._speed_at.get(t.id, 0.0) > max_age:
                t.speed, t.eta = 0.0, None
    def pending_on_start(self) -> list[Transfer]:
        with self._lock: return [t for t in self.transfers.values() if t.state not in ("complete", "cancelled")]
    def load(self) -> list[Transfer]:
        try: rows = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError): return []
        if not isinstance(rows, list): return []
        loaded = []
        with self._lock:
            for row in rows:
                try:
                    t = Transfer(**{k: v for k, v in row.items() if k in Transfer.__dataclass_fields__})
                    t.kind = DownloadKind(t.kind).value
                    root = Path(t.folder).expanduser().resolve()
                    dest = Path(t.destination).expanduser().resolve()
                    if dest.parent != root or not dest.name or t.state == "complete": continue
                    t.folder, t.destination, t.state = str(root), str(dest), "paused"
                    t.speed, t.eta = 0.0, None
                    part = Path(str(dest) + ".part")
                    t.received = part.stat().st_size if part.exists() else 0
                    self.transfers[t.id] = t; self._pause[t.id] = threading.Event(); self._cancel[t.id] = threading.Event()
                    loaded.append(t)
                except (TypeError, ValueError, OSError, AttributeError): continue
        return loaded
    def resume_all(self):
        for t in self.pending_on_start(): self.resume(t.id)
    def pause(self, ident: str):
        with self._lock:
            if ident not in self.transfers: return
            self._pause[ident].set()
            if self.transfers[ident].state == "queued": self.transfers[ident].state = "paused"
            t = self.transfers[ident]
        self._emit(t)
    def resume(self, ident: str):
        with self._lock:
            if ident not in self.transfers or self.transfers[ident].state in ("complete", "cancelled"): return
            self._pause[ident].clear(); self._cancel[ident].clear(); self._submit(ident)
            future = self._futures.get(ident)
            if future and not future.done() and self.transfers[ident].state == "paused":
                future.add_done_callback(lambda _future, key=ident: self._resume_after_pause(key))
    def _resume_after_pause(self, ident: str):
        with self._lock:
            transfer = self.transfers.get(ident)
            if transfer and transfer.state not in ("complete", "cancelled") and not self._pause[ident].is_set():
                self._submit(ident)
    def cancel(self, ident: str):
        """Cancel a transfer in ANY state. A running worker cleans up itself; otherwise we do it here."""
        with self._lock:
            t = self.transfers.get(ident)
            if not t or t.state in ("complete", "cancelled"): return
            self._cancel[ident].set(); self._pause[ident].clear()
            future = self._futures.get(ident)
            running = bool(future and not future.done() and not future.cancel())
            if running: return
            self._cleanup_part(t); t.state = "cancelled"; t.speed = 0.0; t.eta = None
        self._emit(t)
    def clear_finished(self) -> list[str]:
        """Forget completed and cancelled transfers (files on disk are untouched). Returns the removed ids."""
        with self._lock:
            gone = [i for i, t in self.transfers.items() if t.state in ("complete", "cancelled")]
            for i in gone:
                for table in (self.transfers, self._futures, self._pause, self._cancel): table.pop(i, None)
        if gone: self._persist()
        return gone
    def _emit(self, t: Transfer, persist: bool = True):
        if persist: self._persist()
        try: self.on_update(Transfer(**asdict(t)))
        except Exception: pass
    def _persist(self):
        """Write unfinished transfers atomically. Called on STATE changes only, never per progress tick."""
        with self._lock:
            rows = [asdict(t) for t in self.transfers.values() if t.state not in ("complete", "cancelled")]
        path, tmp = self.state_path, None
        with self._io_lock:
            try:
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                os.chmod(path.parent, 0o700)
                fd, tmp = tempfile.mkstemp(prefix="transfers-", dir=path.parent)
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(rows, f, indent=2); f.write("\n"); f.flush(); os.fsync(f.fileno())
                os.replace(tmp, path); os.chmod(path, 0o600)
            except OSError:
                if tmp:
                    try: os.unlink(tmp)
                    except OSError: pass
    def _emit_progress(self, t: Transfer, force: bool = False):
        """force=True marks a state change (persisted); otherwise a throttled UI-only progress update."""
        now = time.monotonic(); last = getattr(t, "_last_emit", 0.0)
        if not force and now - last < .25: return
        setattr(t, "_last_emit", now)
        self._emit(t, persist=force)
    def _safe_paths(self, t: Transfer) -> tuple[Path, Path]:
        root = Path(t.folder).resolve(); target = Path(t.destination)
        if target.parent.resolve() != root or not target.name: raise TransferError("Unsafe destination path.")
        part = Path(str(target) + ".part")
        if part.parent.resolve() != root: raise TransferError("Unsafe partial-file path.")
        return target, part
    @staticmethod
    def _open_part(path: Path, append: bool):
        flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if append else os.O_TRUNC)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags, 0o600)
        return os.fdopen(fd, "ab" if append else "wb")
    def _run(self, ident: str):
        with self._condition:
            while self._active_workers >= self.max_workers:
                if self._cancel[ident].is_set():
                    self._cleanup_part(self.transfers[ident]); self.transfers[ident].state = "cancelled"; self._emit_progress(self.transfers[ident], True); return
                if self._pause[ident].is_set():
                    self.transfers[ident].state = "paused"; self._emit_progress(self.transfers[ident], True); return
                self._condition.wait(timeout=.1)
            self._active_workers += 1
        try: self._run_transfer(ident)
        finally:
            with self._condition:
                self._active_workers -= 1; self._condition.notify_all()
    def _open(self, url: str, headers: dict) -> requests.Response:
        """GET with manual, policy-checked redirects (the API key is never on this session)."""
        for hop in range(self.max_redirects + 1):
            response = self.session.get(url, headers=headers, stream=True, timeout=(10, 90), allow_redirects=False)
            if response.status_code not in (301, 302, 303, 307, 308): return response
            location = response.headers.get("Location", ""); response.close()
            if hop >= self.max_redirects: raise TransferError("The download server redirected too many times.")
            target = urljoin(url, location)
            if not self.redirect_ok(target): raise TransferError("The download server redirected to an address that was refused.")
            url = target
        raise TransferError("The download server redirected too many times.")
    _AUTH_CODES = frozenset({"BAD_TOKEN", "NO_AUTH"})
    @staticmethod
    def _error_info(response) -> tuple[str, str]:
        """(code, detail) from a small JSON error body such as TorBox's; ("", "") for anything else.

        Only reads JSON bodies, at most 4 KB, and never returns URLs or token values.
        """
        try:
            ctype = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json": return "", ""
            raw = b""
            for chunk in response.iter_content(chunk_size=1024):
                raw += chunk
                if len(raw) >= 4096: break
            body = json.loads(raw[:4096].decode("utf-8", errors="replace"))
        except Exception:
            return "", ""
        if not isinstance(body, dict): return "", ""
        def clean(value) -> str:
            text = re.sub(r"https?://\S+", "[link]", str(value or ""))
            text = re.sub(r"(?i)(token|apikey|api_key|key)=[^&\s]+", r"\1=[redacted]", text)
            return re.sub(r"\s+", " ", text).strip()[:200]
        return clean(body.get("error")), clean(body.get("detail") or body.get("message"))
    @staticmethod
    def _describe(code: str, detail: str, fallback: str) -> str:
        if detail: return f"TorBox: {detail}"
        if code: return f"TorBox: {code}"
        return fallback
    def _fail_auth(self):
        if self.on_auth_error:
            try: self.on_auth_error()
            except Exception: pass
        raise TransferError("TorBox rejected your API key. Reconnect to continue this download.")
    def _run_transfer(self, ident: str):
        t = self.transfers[ident]
        try:
            target, part = self._safe_paths(t)
            t.state = "downloading"; t.error = ""; self._emit_progress(t, True)
            failures = 0
            while True:
                if self._cancel[ident].is_set(): raise _Cancelled()
                if self._pause[ident].is_set(): raise _Paused()
                offset = part.stat().st_size if part.exists() else 0
                try:
                    url = self.link_resolver(DownloadKind(t.kind), t.download_id, t.file_id, zip_link=t.zip_link)
                except TorBoxError as exc:
                    if exc.auth_error: self._fail_auth()
                    failures += 1
                    if exc.retryable and failures < self.max_retries:
                        self._retry_wait(failures - 1, ident, exc.retry_after); continue
                    raise TransferError(str(exc) or "TorBox could not provide a download link.") from None
                headers = {"Accept-Encoding": "identity"}   # byte counts must match what is written to disk
                if offset: headers["Range"] = f"bytes={offset}-"
                try: response = self._open(url, headers)
                except requests.RequestException:
                    failures += 1
                    if failures < self.max_retries: self._retry_wait(failures - 1, ident); continue
                    raise TransferError("Could not reach the download server after retries.") from None
                status = response.status_code
                if status in (401, 403, 410):
                    code, detail = self._error_info(response); response.close()
                    if code in self._AUTH_CODES: self._fail_auth()
                    if code or detail:   # a TorBox API error (plan limit, not cached...), not an expired CDN link: retrying won't help
                        raise TransferError(self._describe(code, detail, "TorBox refused this download."))
                    failures += 1
                    if failures < self.max_retries: self._retry_wait(failures - 1, ident); continue   # re-resolve a fresh link
                    raise TransferError("Download link expired or was rejected. Try again.")
                if status == 416:
                    response.close()
                    if t.expected_size and offset == t.expected_size:
                        target = self._publish(part, target); t.destination = str(target); t.received = offset; t.state = "complete"; self._emit_progress(t, True); return
                    failures += 1
                    if failures >= self.max_retries: raise TransferError("The server would not resume this download.")
                    if part.exists(): part.unlink()
                    continue
                if status == 429 or status >= 500:
                    retry_after = self._int_header(response.headers.get("Retry-After")); response.close(); failures += 1
                    if failures < self.max_retries: self._retry_wait(failures - 1, ident, retry_after); continue
                    raise TransferError(f"Download server returned HTTP {status}.")
                if status not in (200, 206):
                    code, detail = self._error_info(response); response.close()
                    if code in self._AUTH_CODES: self._fail_auth()
                    raise TransferError(self._describe(code, detail, f"Download server returned HTTP {status}."))
                if t.zip_link:
                    # A ZIP must never be text or JSON. TorBox can answer 200 with an error document;
                    # without this check it would be saved as a "completed" .zip.
                    ctype = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    if ctype == "application/json" or ctype.startswith("text/"):
                        code, detail = self._error_info(response); response.close()
                        if code in self._AUTH_CODES: self._fail_auth()
                        raise TransferError(self._describe(code, detail, "TorBox returned an error page instead of a ZIP file."))
                if offset and status == 200: offset = 0   # server ignored Range: start over
                if status == 206:
                    match = re.match(r"bytes (\d+)-(\d+)/(\d+|\*)", response.headers.get("Content-Range", ""))
                    if match and int(match.group(1)) != offset:
                        response.close(); raise TransferError("Server returned an unexpected range for resume.")
                content_length = self._int_header(response.headers.get("Content-Length"))
                total = t.expected_size or self._range_total(response.headers.get("Content-Range"))
                if total is None and content_length is not None: total = offset + content_length
                if total: t.total_size = total
                written = 0; start = time.monotonic(); last_time = start; last_bytes = offset
                try:
                    with self._open_part(part, bool(offset and status == 206)) as output:
                        for chunk in response.iter_content(chunk_size=64 * 1024):
                            if self._cancel[ident].is_set(): raise _Cancelled()
                            if self._pause[ident].is_set(): raise _Paused()
                            if not chunk: continue
                            output.write(chunk); written += len(chunk); t.received = offset + written
                            now = time.monotonic()
                            if now - last_time >= .5:
                                t.speed = (t.received - last_bytes) / (now - last_time)
                                t.eta = max(0, int((total - t.received) / t.speed)) if total and t.speed > 0 else None
                                last_time, last_bytes = now, t.received
                                self._speed_at[ident] = now
                                self._emit_progress(t)
                        output.flush(); os.fsync(output.fileno())
                except (_Paused, _Cancelled):
                    response.close(); raise
                except requests.RequestException:
                    # NOTE: must come before `except OSError` -- requests' exceptions ARE OSErrors.
                    response.close()
                    if written: failures = 0   # progress was made: a flaky link must not burn the retry budget
                    failures += 1
                    if failures < self.max_retries: self._retry_wait(failures - 1, ident); continue
                    raise TransferError("Connection interrupted after retries; the partial file is kept for resume.") from None
                except OSError as exc:
                    response.close()
                    if exc.errno in (28, 13, 1, 30): raise TransferError("Cannot write the download: the disk is full or permission was denied.") from None
                    raise TransferError("Could not write the download file.") from None
                response.close()
                t.received = offset + written
                if content_length is not None and written != content_length:
                    failures += 1
                    if failures < self.max_retries: self._retry_wait(failures - 1, ident); continue
                    raise TransferError("Download was incomplete; the partial file is kept for resume.")
                final_size = part.stat().st_size
                if total and final_size != total:
                    failures += 1
                    if failures < self.max_retries: self._retry_wait(failures - 1, ident); continue
                    raise TransferError("Downloaded size did not match the expected size; the partial file is kept.")
                target = self._publish(part, target); t.destination = str(target)
                t.received = final_size; t.speed = 0; t.eta = None; t.state = "complete"; t.error = ""; self._emit_progress(t, True); return
        except _Paused:
            t.state = "paused"; t.speed = 0; t.eta = None; self._emit_progress(t, True)
        except _Cancelled:
            self._cleanup_part(t); t.state = "cancelled"; t.speed = 0; t.eta = None; self._emit_progress(t, True)
        except Exception as exc:
            t.state = "failed"; t.speed = 0; t.eta = None
            t.error = exc.args[0] if isinstance(exc, TransferError) else "Download failed. Check the connection and destination folder."
            # Do not log arbitrary exception text: requests errors can contain signed CDN URLs.
            if isinstance(exc, TransferError):
                logger.warning("Transfer %s failed: %s", t.id, t.error)
            else:
                logger.error("Transfer %s failed with unexpected exception type %s", t.id, type(exc).__name__)
            self._emit_progress(t, True)
    @staticmethod
    def _int_header(value):
        try: return int(value) if value is not None else None
        except (TypeError, ValueError): return None
    @staticmethod
    def _range_total(value):
        m = re.match(r"bytes \d+-\d+/(\d+)$", value or "")
        return int(m.group(1)) if m else None
    def _retry_wait(self, attempt, ident, minimum=None):
        t = self.transfers.get(ident)
        if t: t.speed, t.eta = 0.0, None
        delay = min(2 ** attempt, 8)
        if minimum: delay = min(max(delay, minimum), 60)
        for _ in range(int(delay * 10)):
            if self._cancel[ident].is_set(): raise _Cancelled()
            if self._pause[ident].is_set(): raise _Paused()
            time.sleep(.1)
    def _publish(self, part: Path, target: Path):
        """Move the finished .part into place without ever overwriting an existing file."""
        folder = target.parent.resolve(); stem, suffix = os.path.splitext(target.name)
        for i in range(10000):
            candidate = target if i == 0 else folder / f"{stem} ({i}){suffix}"
            if candidate.parent.resolve() != folder: raise TransferError("Unsafe destination path.")
            try:
                os.link(part, candidate)
            except FileExistsError: continue
            except OSError:
                # Hard links are not available on FAT/exFAT and many network/FUSE mounts: reserve the
                # name exclusively, then rename over our own placeholder.
                try: fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                except FileExistsError: continue
                except OSError: raise TransferError("Could not finalize the downloaded file in this folder.") from None
                os.close(fd)
                try: os.replace(part, candidate)
                except OSError:
                    try: os.unlink(candidate)
                    except OSError: pass
                    raise TransferError("Could not finalize the downloaded file in this folder.") from None
            else:
                part.unlink(missing_ok=True)
            try: os.chmod(candidate, 0o666 & ~_UMASK)   # .part files are private; finished files follow the user's umask
            except OSError: pass
            return candidate
        raise TransferError("Could not find a free output filename.")
    def _cleanup_part(self, t):
        try: Path(t.destination + ".part").unlink(missing_ok=True)
        except OSError: pass
