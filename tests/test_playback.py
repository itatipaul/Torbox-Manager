from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock

from torbox_manager.playback import PlayerUnavailableError, find_player, launch_player, watch_player


class PlayerAvailabilityTests(unittest.TestCase):
    def test_resolves_command_using_path_lookup(self):
        lookup = Mock(return_value="/usr/bin/mpv")
        self.assertEqual(find_player("mpv", which=lookup), "/usr/bin/mpv")
        lookup.assert_called_once_with("mpv")

    def test_reports_missing_command(self):
        with self.assertRaisesRegex(PlayerUnavailableError, "vlc"):
            find_player("vlc", which=lambda _name: None)

    def test_absolute_executable_path_does_not_need_path_lookup(self):
        with __import__("tempfile").TemporaryDirectory() as td:
            executable = Path(td) / "mpv"
            executable.write_text("#!/bin/sh\n")
            executable.chmod(0o755)
            self.assertEqual(find_player(str(executable), which=lambda _name: None), str(executable))

    def test_launch_is_shell_free_and_suppresses_child_stdio(self):
        popen = Mock()
        with __import__("unittest.mock", fromlist=["patch"]).patch("torbox_manager.playback.find_player", return_value="mpv"):
            launch_player("mpv", "movie; touch nope", "https://cdn.example/movie.mkv", popen=popen)
        argv, kwargs = popen.call_args
        # mpv: "=" form for the title (mpv rejects "--force-media-title <title>") and the link on stdin, not in argv
        self.assertEqual(argv[0], ["mpv", "--force-media-title=movie; touch nope", "--playlist=-"])
        self.assertNotIn("https://cdn.example/movie.mkv", " ".join(argv[0]))
        popen.return_value.stdin.write.assert_called_once_with(b"https://cdn.example/movie.mkv\n")
        popen.return_value.stdin.close.assert_called_once()
        self.assertIs(kwargs["stdin"], subprocess.PIPE)
        self.assertIs(kwargs["stdout"], subprocess.DEVNULL)
        self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
        self.assertTrue(kwargs["start_new_session"])

    def test_other_players_get_the_url_as_an_argument_and_no_stdin(self):
        popen = Mock()
        with __import__("unittest.mock", fromlist=["patch"]).patch("torbox_manager.playback.find_player", return_value="vlc"):
            launch_player("vlc", "movie", "https://cdn.example/movie.mkv", popen=popen)
        argv, kwargs = popen.call_args
        self.assertEqual(argv[0], ["vlc", "https://cdn.example/movie.mkv"]); self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
        popen.return_value.stdin.write.assert_not_called()

    def test_a_player_that_already_exited_does_not_break_launch(self):
        popen = Mock(); popen.return_value.stdin.write.side_effect = BrokenPipeError()
        with __import__("unittest.mock", fromlist=["patch"]).patch("torbox_manager.playback.find_player", return_value="mpv"):
            self.assertIs(launch_player("mpv", "m", "https://cdn.example/m.mkv", popen=popen), popen.return_value)

    def test_invalid_url_rejected_before_process_creation(self):
        popen = Mock()
        with __import__("unittest.mock", fromlist=["patch"]).patch("torbox_manager.playback.find_player", return_value="mpv"):
            with self.assertRaises(ValueError):
                launch_player("mpv", "movie", "file:///etc/passwd", popen=popen)
        popen.assert_not_called()


@unittest.skipUnless(__import__("shutil").which("mpv"), "needs mpv installed")
class RealMpvAcceptsOurArguments(unittest.TestCase):
    """The mocked tests only check what we would run. This runs the real mpv with exactly our arguments (plus flags that
    make it headless) against a local server: the old argument form made mpv exit at once with 'option requires parameter'."""
    def play(self, title):
        import http.server, tempfile, threading, wave, struct, math, os, shutil
        from torbox_manager.transfers import player_plan
        folder = tempfile.mkdtemp()
        with wave.open(os.path.join(folder, "tone.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 12))) for i in range(4000)))
        hits = []
        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k): super().__init__(*a, directory=folder, **k)
            def log_message(self, fmt, *args): hits.append(self.path)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/tone.wav?token=SECRET"
            argv, stdin_text = player_plan("mpv", title, url)
            argv = [argv[0], "--no-config", "--vo=null", "--ao=null", *argv[1:]]
            done = subprocess.run(argv, input=(stdin_text or "").encode(), capture_output=True, timeout=30)
            return done, hits, argv
        finally:
            server.shutdown(); shutil.rmtree(folder, ignore_errors=True)
    def test_mpv_plays_with_our_arguments(self):
        done, hits, argv = self.play("Movie 2024")
        self.assertEqual(done.returncode, 0, done.stdout.decode()[-300:] + done.stderr.decode()[-300:])
        self.assertTrue(any("/tone.wav?token=SECRET" in h for h in hits), hits)
        self.assertNotIn("token=SECRET", " ".join(argv))              # the link is not on the command line
    def test_awkward_titles_are_safe(self):
        for title in ("--fullscreen", 'A=B "quoted" title', "x; touch /tmp/pwned"):
            done, hits, _ = self.play(title)
            self.assertEqual(done.returncode, 0, (title, done.stderr.decode()[-200:]))

class WatchPlayerTests(unittest.TestCase):
    def run_watch(self, code, elapsed):
        ticks = iter([0.0, elapsed]); reported = []
        proc = Mock(); proc.wait.return_value = code
        watch_player(proc, reported.append, clock=lambda: next(ticks)).join(2)
        proc.wait.assert_called_once()   # the child is always reaped
        return reported
    def test_quick_nonzero_exit_is_reported(self): self.assertEqual(self.run_watch(2, 1.5), [2])
    def test_clean_exit_is_not_reported(self): self.assertEqual(self.run_watch(0, 1.0), [])
    def test_failure_after_long_playback_is_not_reported(self): self.assertEqual(self.run_watch(1, 600.0), [])
    def test_wait_errors_never_raise(self):
        proc = Mock(); proc.wait.side_effect = OSError("gone")
        watch_player(proc, lambda c: None).join(2)

if __name__ == "__main__":
    unittest.main()
