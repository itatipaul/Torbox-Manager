from __future__ import annotations
import json, os, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import requests
from torbox_manager.api import TorBoxClient, TorBoxError
from torbox_manager.actions import ActionService, supported_controls
from torbox_manager.events import TransitionDetector
from torbox_manager.models import Download, DownloadKind, StatusGroup
from torbox_manager.settings import Settings, validate_player_command
from torbox_manager.transfers import TransferManager, player_argv, sanitize_filename

API_KEY="unit-test-secret-key"
class FakeResponse:
    def __init__(self,status=200,body=None,headers=None,text=""): self.status_code=status; self.ok=status<400; self._body=body; self.headers=headers or {}; self.text=text
    def json(self):
        if isinstance(self._body,Exception): raise self._body
        return self._body
class FakeSession:
    def __init__(self,response=None): self.response=response or FakeResponse(200,{"success":True,"data":"https://cdn.example/file.mkv"}); self.headers={}; self.calls=[]
    def get(self,*args,**kwargs): self.calls.append((args,kwargs)); return self.response
    def post(self,*args,**kwargs): self.calls.append((args,kwargs)); return self.response

class ApiActionTests(unittest.TestCase):
    def test_action_service_readiness_and_supported_controls(self):
        pending=Download(5,DownloadKind.WEB,"pending",state="downloading",status_group=StatusGroup.DOWNLOADING)
        with self.assertRaises(ValueError): ActionService(TorBoxClient(API_KEY)).download_link(pending)
        self.assertEqual(supported_controls(pending),("delete",))
        torrent=Download(5,DownloadKind.TORRENT,"finished",state="cached",status_group=StatusGroup.READY,cached=True)
        session=FakeSession(); service=ActionService(TorBoxClient(API_KEY,session))
        self.assertEqual(service.download_link(torrent,file_id=2),"https://cdn.example/file.mkv")
    def test_link_query_schema_by_type(self):
        for kind,field in ((DownloadKind.TORRENT,"torrent_id"),(DownloadKind.USENET,"usenet_id"),(DownloadKind.WEB,"web_id")):
            session=FakeSession(); client=TorBoxClient(API_KEY,session=session)
            url=client.request_download_link(kind,91,file_id=6)
            args,kw=session.calls[0]
            self.assertEqual(url,"https://cdn.example/file.mkv")
            route={DownloadKind.TORRENT:"torrents",DownloadKind.USENET:"usenet",DownloadKind.WEB:"webdl"}[kind]
            self.assertEqual(args[0],f"{client.base_url}/{route}/requestdl")
            self.assertEqual(kw["params"],{"token":API_KEY,field:91,"redirect":"true","file_id":6})
            self.assertFalse(kw["allow_redirects"])
    def test_zip_link_query_and_web_key(self):
        s=FakeSession(); c=TorBoxClient(API_KEY,s)
        c.request_download_link("web",9,zip_link=True)
        self.assertEqual(s.calls[0][1]["params"],{"token":API_KEY,"web_id":9,"redirect":"true","zip_link":"true"})
    def test_zip_permalink_matches_browser_redirect_flow(self):
        c=TorBoxClient(API_KEY)
        url=c.download_permalink("torrent",9,zip_link=True)
        self.assertTrue(url.startswith(f"{c.base_url}/torrents/requestdl?"))
        self.assertIn("token=unit-test-secret-key", url)
        self.assertIn("torrent_id=9", url)
        self.assertIn("redirect=true", url)
        self.assertIn("zip_link=true", url)
    def test_download_link_accepts_download_url_field(self):
        s=FakeSession(FakeResponse(200,{"success":True,"data":{"download_url":"https://cdn.example/movie.mkv"}}))
        self.assertEqual(TorBoxClient(API_KEY,s).request_download_link("torrent",4,file_id=2),"https://cdn.example/movie.mkv")
    def test_download_link_accepts_bare_plain_text_url(self):
        s=FakeSession(FakeResponse(200,ValueError("not JSON"),text="https://cdn.example/movie.mkv\n"))
        self.assertEqual(TorBoxClient(API_KEY,s).request_download_link("torrent",4,file_id=2),"https://cdn.example/movie.mkv")
    def test_download_link_accepts_top_level_url_field(self):
        s=FakeSession(FakeResponse(200,{"success":True,"url":"https://cdn.example/movie.mkv"}))
        self.assertEqual(TorBoxClient(API_KEY,s).request_download_link("torrent",4,file_id=2),"https://cdn.example/movie.mkv")
    def test_download_link_accepts_safe_307_location_without_following_it(self):
        s=FakeSession(FakeResponse(307,headers={"Location":"https://cdn.example/movie.mkv"}))
        self.assertEqual(TorBoxClient(API_KEY,s).request_download_link("torrent",4,file_id=2),"https://cdn.example/movie.mkv")
        self.assertFalse(s.calls[0][1]["allow_redirects"])
        self.assertEqual(s.calls[0][1]["params"]["redirect"],"true")
    def test_download_link_rejects_api_key_in_307_location(self):
        s=FakeSession(FakeResponse(307,headers={"Location":f"https://cdn.example/movie.mkv?token={API_KEY}"}))
        with self.assertRaises(TorBoxError) as ctx: TorBoxClient(API_KEY,s).request_download_link("torrent",4,file_id=2)
        self.assertNotIn(API_KEY,str(ctx.exception))
    def test_zip_link_falls_back_to_json_after_unusable_redirect(self):
        class SequenceSession(FakeSession):
            def __init__(self):
                super().__init__()
                self.responses = [
                    FakeResponse(307, headers={"Location": "/not-a-cdn-url"}),
                    FakeResponse(200, {"success": True, "data": {"url": "https://cdn.example/archive.zip"}}),
                ]
            def get(self, *args, **kwargs):
                self.calls.append((args, kwargs))
                return self.responses.pop(0)

        session = SequenceSession()
        url = TorBoxClient(API_KEY, session).request_download_link("torrent", 4, zip_link=True)
        self.assertEqual(url, "https://cdn.example/archive.zip")
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(session.calls[0][1]["params"]["redirect"], "true")
        self.assertEqual(session.calls[1][1]["params"]["redirect"], "false")
    def test_control_schemas_and_unsupported_actions(self):
        s=FakeSession(FakeResponse(200,{"success":True,"data":{"ok":True}})); c=TorBoxClient(API_KEY,s)
        c.control_download("torrent",12,"pause")
        self.assertEqual(s.calls[0][0][0],c.base_url+"/torrents/controltorrent")
        self.assertEqual(s.calls[0][1]["json"],{"torrent_id":12,"operation":"pause"})
        with self.assertRaises(ValueError): c.control_download("web",12,"resume")
    def test_key_scrubbed_from_error_and_returned_url(self):
        s=FakeSession(FakeResponse(403,{"success":False,"detail":f"bad {API_KEY} https://x.invalid/?token={API_KEY}"}))
        with self.assertRaises(TorBoxError) as ctx: TorBoxClient(API_KEY,s).request_download_link("torrent",1)
        self.assertNotIn(API_KEY,str(ctx.exception)); self.assertNotIn("https://",str(ctx.exception))
        s=FakeSession(FakeResponse(200,{"success":True,"data":f"https://cdn.invalid/?key={API_KEY}"}))
        with self.assertRaises(TorBoxError): TorBoxClient(API_KEY,s).request_download_link("torrent",1)
    def test_download_link_failure_is_logged_with_reason_but_without_secrets(self):
        s=FakeSession(FakeResponse(403,{"success":False,"error":"NOT_READY","detail":f"File is not ready; token={API_KEY} https://cdn.invalid/?sig=secret"}))
        with self.assertLogs("torbox_manager.api", level="WARNING") as captured:
            with self.assertRaises(TorBoxError): TorBoxClient(API_KEY,s).request_download_link("torrent",1)
        output="\n".join(captured.output)
        self.assertIn("NOT_READY",output); self.assertIn("File is not ready",output); self.assertIn("status=403",output)
        self.assertNotIn(API_KEY,output); self.assertNotIn("https://cdn.invalid",output); self.assertNotIn("sig=secret",output)
    def test_non_url_response_string_is_reported_safely(self):
        value=f"Download link unavailable; token={API_KEY} https://cdn.invalid/file?sig=secret"
        s=FakeSession(FakeResponse(200,{"success":True,"data":value}))
        with self.assertLogs("torbox_manager.api", level="WARNING") as captured:
            with self.assertRaises(TorBoxError) as ctx: TorBoxClient(API_KEY,s).request_download_link("torrent",1)
        self.assertIn("Download link unavailable",str(ctx.exception))
        for output in (str(ctx.exception), "\n".join(captured.output)):
            self.assertNotIn(API_KEY,output); self.assertNotIn("https://cdn.invalid",output); self.assertNotIn("sig=secret",output)
    def test_request_errors_do_not_surface_request_url(self):
        class BadSession(FakeSession):
            def get(self,*args,**kwargs): raise requests.ConnectionError(f"failed https://api/?token={API_KEY}")
        with self.assertRaises(TorBoxError) as ctx: TorBoxClient(API_KEY,BadSession()).request_download_link("torrent",3)
        self.assertNotIn(API_KEY,str(ctx.exception)); self.assertNotIn("https://",str(ctx.exception))
        self.assertFalse(hasattr(TorBoxClient(API_KEY),"api_key"))

class SettingsAndPlayerTests(unittest.TestCase):
    def test_settings_clamp_save_mode_and_corruption(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"settings.json"
            with patch.object(Settings,"_path",return_value=path):
                path.parent.mkdir(exist_ok=True); path.write_text(json.dumps({"active_interval":1,"idle_interval":1,"concurrent_transfers":99,"player_command":"mpv;echo"}))
                loaded=Settings.load()
                self.assertEqual((loaded.active_interval,loaded.idle_interval,loaded.concurrent_transfers),(15,60,6))
                self.assertEqual(loaded.player_command,"mpv")
                loaded.save(); self.assertEqual(path.stat().st_mode & 0o777,0o600)
                loaded.notifications=False; loaded.save(); self.assertFalse(Settings.load().notifications)
                path.write_text("{bad json")
                self.assertEqual(Settings.load(),Settings())
    def test_player_argv_has_no_shell_expansion(self):
        with tempfile.TemporaryDirectory() as td:
            exe=Path(td)/"mpv"; exe.write_text("#!/bin/sh\n"); exe.chmod(0o755)
            argv=player_argv(str(exe),"A; touch x.mkv","https://cdn.invalid/a?sig=1")
            self.assertEqual(argv[:3],[str(exe),"--force-media-title=A; touch x.mkv","--"])
            self.assertEqual(argv[-1],"https://cdn.invalid/a?sig=1")
        self.assertEqual(validate_player_command("mpv --y"),"mpv")
        with self.assertRaises(ValueError): player_argv("mpv;touch /tmp/x","title","https://cdn.invalid/a")
    def test_vlc_does_not_receive_mpv_only_options(self):
        url="https://cdn.invalid/a?sig=1"
        self.assertEqual(player_argv("vlc","A movie.mkv",url),["vlc",url])
        self.assertEqual(player_argv("cvlc","A movie.mkv",url),["cvlc",url])

class EventTests(unittest.TestCase):
    def item(self,state,group): return Download(1,DownloadKind.TORRENT,"sample",state=state,status_group=group)
    def test_first_poll_suppressed_and_transition_deduped(self):
        detector=TransitionDetector(stalled_after=10)
        self.assertEqual(detector.observe([self.item("downloading",StatusGroup.DOWNLOADING)],now=0),[])
        ready=self.item("completed",StatusGroup.READY)
        self.assertEqual([e.event for e in detector.observe([ready],now=1)],["completed"])
        self.assertEqual(detector.observe([ready],now=2),[])
    def test_failed_transition_and_stalled_delay(self):
        detector=TransitionDetector(stalled_after=10)
        running=self.item("downloading",StatusGroup.DOWNLOADING); detector.observe([running],now=0)
        self.assertEqual([e.event for e in detector.observe([self.item("failed",StatusGroup.INACTIVE)],now=1)],["failed"])
        stalled=TransitionDetector(stalled_after=10); d=self.item("stalled",StatusGroup.DOWNLOADING)
        stalled.observe([d],now=0); self.assertEqual(stalled.observe([d],now=9),[])
        self.assertEqual([e.event for e in stalled.observe([d],now=10)],["stalled"])

DATA=b"abcdefgh"*100000
REQUESTS=[]
class RangeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        req=self.headers.get("Range"); REQUESTS.append(req)
        start=int(req.split("=")[1].split("-")[0]) if req else 0
        body=DATA[start:]
        self.send_response(206 if req else 200)
        if req:self.send_header("Content-Range",f"bytes {start}-{len(DATA)-1}/{len(DATA)}")
        self.send_header("Content-Length",str(len(body))); self.end_headers()
        for pos in range(0,len(body),4096):
            try: self.wfile.write(body[pos:pos+4096]); self.wfile.flush(); time.sleep(.004)
            except (BrokenPipeError,ConnectionResetError): return
    def log_message(self,*_): pass

class TransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),RangeHandler); cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.url=f"http://127.0.0.1:{cls.server.server_port}/media"
    @classmethod
    def tearDownClass(cls): cls.server.shutdown();cls.server.server_close()
    def wait_state(self,manager,transfer,state,timeout=12):
        limit=time.time()+timeout
        while time.time()<limit:
            if manager.transfers[transfer.id].state==state:return
            time.sleep(.02)
        self.fail(f"transfer did not reach {state}: {manager.transfers[transfer.id]}")
    def test_pause_range_resume_and_publish(self):
        REQUESTS.clear()
        with tempfile.TemporaryDirectory() as td:
            resolved=[]
            def resolve(*args,**kwargs): resolved.append(time.monotonic()); return self.url
            manager=TransferManager(resolve,state_path=Path(td)/"state.json",max_retries=3)
            transfer=manager.enqueue("torrent",1,7,"../media.mkv",td,len(DATA))
            limit=time.time()+5
            while time.time()<limit and manager.transfers[transfer.id].received<150000:time.sleep(.01)
            manager.pause(transfer.id);self.wait_state(manager,transfer,"paused")
            part=Path(transfer.destination+".part");self.assertTrue(part.exists());self.assertLess(part.stat().st_size,len(DATA))
            manager.resume(transfer.id);self.wait_state(manager,transfer,"complete")
            output=Path(transfer.destination);self.assertTrue(output.exists());self.assertEqual(output.read_bytes(),DATA)
            self.assertTrue(any(x is not None for x in REQUESTS)); self.assertFalse(part.exists())
            self.assertGreaterEqual(len(resolved),2)
            saved=(Path(td)/"state.json").read_text();self.assertNotIn("token",saved.lower());self.assertNotIn(self.url,saved)
            manager.close()
    def test_safe_filename_suffix_and_cancel(self):
        self.assertEqual(Path(sanitize_filename("../../etc/passwd")).name,sanitize_filename("../../etc/passwd"))
        with tempfile.TemporaryDirectory() as td:
            Path(td,"video.mp4").write_text("existing")
            manager=TransferManager(lambda *a,**kw:self.url,state_path=Path(td)/"queue.json")
            first=manager.enqueue("web",4,None,"video.mp4",td,len(DATA))
            second=manager.enqueue("web",5,None,"video.mp4",td,len(DATA))
            self.assertNotEqual(first.destination,second.destination)
            manager.cancel(first.id)
            limit=time.time()+4
            while time.time()<limit and manager.transfers[first.id].state!="cancelled":time.sleep(.01)
            self.assertEqual(manager.transfers[first.id].state,"cancelled")
            manager.close()
    def test_queue_roundtrip_paused_and_private_file(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td)/"q.json"; root=Path(td)/"downloads";root.mkdir()
            row={"id":"persisted","kind":"torrent","download_id":2,"file_id":3,"name":"x.mkv","folder":str(root),"destination":str(root/"x.mkv"),"expected_size":10,"zip_link":False,"state":"downloading","received":4,"speed":1.0,"eta":6,"error":""}
            state.write_text(json.dumps([row]));os.chmod(state,0o600)
            (root/"x.mkv.part").write_bytes(b"abcd")   # progress is read from the real .part file, not stale JSON
            manager=TransferManager(lambda *a,**kw:self.url,state_path=state);loaded=manager.load()
            self.assertEqual(len(loaded),1);self.assertEqual(loaded[0].state,"paused");self.assertEqual(loaded[0].received,4)
            self.assertEqual(state.stat().st_mode&0o777,0o600);self.assertNotIn("url",state.read_text().lower())
            manager.close()

if __name__=="__main__":unittest.main()
