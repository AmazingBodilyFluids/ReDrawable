"""Pairing, the key gate, the settings file and the tablet-line reader (review items S1-S4, R1, R2).

No Windows and no tablet needed. The tests that log in use a small SSH server on 127.0.0.1 and are
skipped where paramiko is not installed.
"""
import json
import os
import socket
import tempfile
import threading
import time
import types
import unittest

import core
import rmtablet as rt
from test_panel import bare_engine

try:
    import paramiko
except ImportError:  # the unit tests run without it
    paramiko = None


def engine(**cfg):
    e = bare_engine(cfg)
    e.lock = threading.RLock()
    e.saves = []
    e.save = lambda: e.saves.append(dict(e.cfg))
    e.via = "usb"
    e.worker = None
    e.manual_off, e.retry_at = False, 0
    e.status = ("idle", "")
    e.set_status = lambda kind, text: setattr(e, "status", (kind, text))
    e.connects = []
    e.connect = lambda: e.connects.append(1)
    return e


class KeyGate(unittest.TestCase):
    """S2: only the Hybrid keyboard types. In Tablet mode nothing from the tablet presses keys of its choosing."""

    def test_tablet_mode_ignores_typing(self):
        e = bare_engine({"input_mode": "tablet"})
        for line in ("keytap a", "key win 1", "keytap r", "key win 0", "swipe 0 1.0,1.0 2.0,1.0", "swipepick 0"):
            e.tablet_action(line)
        self.assertEqual((e.sent, e.keys.held), ([], set()))

    def test_no_typing_without_the_tablet_screen(self):
        e = bare_engine({"input_mode": "hybrid"})
        e.companion.running = False
        e.tablet_action("keytap a")
        self.assertEqual(e.sent, [])

    def pad_engine(self, mode):
        import touchpad
        e = bare_engine({"input_mode": mode})
        ev = []
        out = types.SimpleNamespace(button=lambda n, d: ev.append((n, d)), move=lambda x, y: None, wheel=lambda n: None)
        e.touchpad = touchpad.TouchPad(out)
        return e, ev

    def test_pad_buttons_only_in_hybrid(self):
        e, ev = self.pad_engine("tablet")
        e.tablet_action("padbtn left 1")
        self.assertEqual(ev, [])
        e, ev = self.pad_engine("hybrid")
        for line in ("padbtn left 1", "padbtn middle 1", "padbtn right 2", "padbtn left", "padbtn right 1 1"):
            e.tablet_action(line)
        self.assertEqual(ev, [("left", True)])              # only left|right and 0|1 are taken
        e.tablet_action("padbtn left 0")
        self.assertEqual(ev, [("left", True), ("left", False)])

    def test_held_pad_button_is_let_go_when_the_screen_changes(self):
        for end in (lambda e: e.tablet_action("kbturn 1"), lambda e: core.Engine.set(e, "input_mode", "tablet"),
                    lambda e: e.on_disconnected(None)):
            e, ev = self.pad_engine("hybrid")
            e.lock, e.save, e.refresh_mapper, e.sync_companion = threading.RLock(), lambda: None, lambda: None, lambda: None
            e.tablet_action("padbtn right 1")
            try:
                end(e)
            except (AttributeError, KeyError, TypeError):
                pass   # the bare engine lacks what follows the release in this path
            self.assertEqual(ev, [("right", True), ("right", False)])

    def test_hybrid_types(self):
        e = bare_engine({"input_mode": "hybrid"})
        e.swipe_space = False
        e.tablet_action("keytap a")
        self.assertEqual(e.sent, [(0x41, False), (0x41, True)])

    def test_panel_buttons_still_work_in_tablet_mode(self):
        e = bare_engine({"input_mode": "tablet", "panel_buttons": [{"t": "Save", "kind": "shortcut", "keys": "ctrl+s"}]})
        e.tablet_action("press 0")
        self.assertEqual(len(e.sent), 4)


class Reader(unittest.TestCase):
    """R2: no line from the tablet ends the reader, and no number that isn't one gets stored."""

    def test_a_bad_line_does_not_end_the_reader(self):
        seen = []

        def action(a):
            seen.append(a)
            if "boom" in a:
                raise ValueError("could not convert string to float: 'x'")
        eng = types.SimpleNamespace(tablet_action=action, changed=lambda: None, mouse=types.SimpleNamespace(end=lambda: None),
                                    keys=types.SimpleNamespace(release_all=lambda: None), refresh_mapper=lambda: None)
        c = core.Companion(eng)

        class Chan:
            def __init__(self):
                self.chunks = [b"ACT:boom x y z\nACT:press ", b"0\n", b""]

            def recv(self, n):
                return self.chunks.pop(0)
        c._read(Chan())
        self.assertEqual(seen, ["boom x y z", "press 0"])
        self.assertTrue(any("ignored a line" in l for l in c.log))

    def test_not_a_number_is_not_stored(self):
        e = bare_engine({"trace_x": 1.0, "trace_y": 2.0, "trace_scale": 1.5})
        e.lock = threading.RLock()
        e.save = e.trace_store = lambda: None
        for line in ("trace nan inf 1", "trace 1 2 NaN", "trace -inf 0 1", "trace 0 +Infinity 1"):
            e.tablet_action(line)
        self.assertEqual((e.cfg["trace_x"], e.cfg["trace_y"], e.cfg["trace_scale"]), (1.0, 2.0, 1.5))
        e.tablet_action("trace 3 4 2")
        self.assertEqual((e.cfg["trace_x"], e.cfg["trace_y"], e.cfg["trace_scale"]), (3.0, 4.0, 2.0))


class SettingsFile(unittest.TestCase):
    """R1: a write can't leave half a file, and a file that can't be read is not taken for an empty one."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)
        real = rt.CONFIG_PATH
        rt.CONFIG_PATH = os.path.join(self.dir, "rmtablet.json")
        self.addCleanup(setattr, rt, "CONFIG_PATH", real)
        self.addCleanup(rt.config_state.update, problem="", detail="")

    def test_no_file_is_a_first_start(self):
        self.assertEqual(rt.load_config(), {})
        self.assertEqual(rt.config_state["problem"], "")

    def test_save_keeps_the_version_before_as_backup(self):
        rt.save_config({"gui": {"n": 1}})
        rt.save_config({"gui": {"n": 2}})
        self.assertEqual(rt.load_config(), {"gui": {"n": 2}})
        with open(rt.CONFIG_PATH + ".bak") as f:
            self.assertEqual(json.load(f), {"gui": {"n": 1}})
        self.assertFalse(os.path.exists(rt.CONFIG_PATH + ".tmp"))

    def test_truncated_file_falls_back_to_the_backup(self):
        rt.save_config({"gui": {"n": 1}, "calibration": {"swap": True}})
        rt.save_config({"gui": {"n": 2}, "calibration": {"swap": True}})
        with open(rt.CONFIG_PATH, "w") as f:
            f.write('{"gui": {"n": 2}, "calibr')           # what a crash in the middle of the old in-place write left
        self.assertEqual(rt.load_config(), {"gui": {"n": 1}, "calibration": {"swap": True}})
        self.assertEqual(rt.config_state["problem"], "backup")

    def test_a_bad_file_is_never_made_the_backup(self):
        rt.save_config({"gui": {"n": 1}})
        rt.save_config({"gui": {"n": 2}})
        with open(rt.CONFIG_PATH, "w") as f:
            f.write("{")
        rt.save_config({"gui": {"n": 3}})
        with open(rt.CONFIG_PATH + ".bak") as f:
            self.assertEqual(json.load(f), {"gui": {"n": 1}})

    def test_unreadable_with_no_backup_is_reported_not_emptied(self):
        with open(rt.CONFIG_PATH, "w") as f:
            f.write("[1, 2")
        self.assertEqual(rt.load_config(), {})
        self.assertEqual(rt.config_state["problem"], "unreadable")

    def test_engine_writes_nothing_until_told_to_start_afresh(self):
        with open(rt.CONFIG_PATH, "w") as f:
            f.write('{"gui": {"theme": "led')
        rt.load_config()
        e = bare_engine()
        e.lock = threading.RLock()
        e.calibration, e.calibrations = None, {}
        e.cfg_problem = rt.config_state["problem"]
        e.save()
        with open(rt.CONFIG_PATH) as f:
            self.assertEqual(f.read(), '{"gui": {"theme": "led')   # untouched
        e.cfg_answer(True)
        self.assertEqual(e.cfg_problem, "")
        self.assertTrue(os.path.exists(e.cfg_kept))
        with open(e.cfg_kept) as f:
            self.assertEqual(f.read(), '{"gui": {"theme": "led')   # kept beside the new one
        self.assertIn("gui", rt.load_config())

    def test_saves_from_many_threads_leave_a_whole_file(self):
        e = bare_engine()
        e.lock = threading.RLock()
        e.calibration, e.calibrations = None, {}

        def many(n):
            for i in range(25):
                e.cfg["paper_mm"] = n * 100 + i
                e.save()
        ts = [threading.Thread(target=many, args=(n,)) for n in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertIn("gui", rt._read_config(rt.CONFIG_PATH))
        self.assertEqual(rt.config_state["problem"], "")


class Adapter(unittest.TestCase):
    def test_usb_bus_only(self):
        real, core.local_address = core.local_address, lambda h: "10.11.99.2"
        self.addCleanup(setattr, core, "local_address", real)
        self.assertIs(core.usb_adapter("10.11.99.1", bus_of=lambda ip: "USB"), True)
        self.assertIs(core.usb_adapter("10.11.99.1", bus_of=lambda ip: "ROOT"), False)   # a VPN's virtual adapter
        self.assertIs(core.usb_adapter("10.11.99.1", bus_of=lambda ip: "PCI"), False)    # Wi-Fi or wired network
        self.assertIsNone(core.usb_adapter("10.11.99.1", bus_of=lambda ip: ""))          # can't tell: the key pin decides

    def test_fingerprint_is_ssh_keygen_style(self):
        import base64
        import hashlib
        blob = b"\x00\x00\x00\x0bssh-ed25519" + bytes(36)
        want = "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
        self.assertEqual(core.key_fingerprint("ssh-ed25519 " + base64.b64encode(blob).decode()), want)
        self.assertEqual(core.key_fingerprint(""), "")


# --------------------------------------------------------------------------- a real SSH login

if paramiko:
    class _Server(paramiko.ServerInterface):
        def __init__(self, log):
            self.log = log

        def get_allowed_auths(self, username):
            return "publickey,password"

        def check_auth_password(self, username, password):
            self.log.append(("password", password))
            return paramiko.AUTH_SUCCESSFUL

        def check_auth_publickey(self, username, key):
            self.log.append(("key", key.get_base64()))
            return paramiko.AUTH_SUCCESSFUL

        def check_channel_request(self, kind, chanid):
            return paramiko.OPEN_SUCCEEDED

        def check_channel_exec_request(self, channel, command):
            self.log.append(("exec", command.decode()))

            def finish():  # after the request is answered, as a real server does
                time.sleep(0.05)
                if command == b"noisy":  # more on stderr than one SSH window holds, then stdout
                    channel.sendall_stderr(b"e" * 3_000_000)
                    channel.sendall(b"done")
                channel.send_exit_status(0)
                channel.close()
            threading.Thread(target=finish, daemon=True).start()
            return True


class FakeTablet:
    """An SSH server on 127.0.0.1 with its own host key; .log holds what clients tried."""

    def __init__(self):
        self.key = paramiko.Ed25519Key.from_private_key_file(self._new_key())
        self.log = []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.line = f"{self.key.get_name()} {self.key.get_base64()}"
        threading.Thread(target=self._serve, daemon=True).start()

    @staticmethod
    def _new_key():
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        fd, path = tempfile.mkstemp()
        with os.fdopen(fd, "wb") as f:
            f.write(Ed25519PrivateKey.generate().private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()))
        return path

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            t = paramiko.Transport(conn)
            t.add_server_key(self.key)
            try:
                t.start_server(server=_Server(self.log))
            except Exception:
                pass

    def close(self):
        self.sock.close()


@unittest.skipUnless(paramiko, "paramiko not installed")
class Pinning(unittest.TestCase):
    """S1, S3, S4 against a real SSH handshake."""

    def setUp(self):
        self.mine, self.other = FakeTablet(), FakeTablet()
        self.addCleanup(self.mine.close)
        self.addCleanup(self.other.close)
        self.keyfile = FakeTablet._new_key()
        self.addCleanup(os.remove, self.keyfile)
        # the engine talks to port 22: send it to the fake tablet in use
        self.now = self.mine
        real_tab, real_key = rt.Tablet, core.ssh_host_key
        test = self

        class Tab(real_tab):
            def __init__(self, host, user, password, **kw):
                super().__init__("127.0.0.1", user, password, port=test.now.port, **kw)

            def install_helper(self):
                return {"ok": 1}

        def key_at(host, timeout=2.0):
            t = paramiko.Transport(socket.create_connection(("127.0.0.1", test.now.port), timeout=2))
            try:
                t.start_client(timeout=2)
                k = t.get_remote_server_key()
                return f"{k.get_name()} {k.get_base64()}"
            finally:
                t.close()
        rt.Tablet, core.ssh_host_key = Tab, key_at
        self.addCleanup(setattr, rt, "Tablet", real_tab)
        self.addCleanup(setattr, core, "ssh_host_key", real_key)
        for name, fake in (("usb_link", lambda h: True), ("usb_adapter", lambda h, bus_of=None: True)):
            self.addCleanup(setattr, core, name, getattr(core, name))
            setattr(core, name, fake)

    def test_the_paired_tablet_logs_in(self):
        e = engine(host_key=self.mine.line, key=self.keyfile)
        tab, info = e.open_tablet()
        tab.close()
        self.assertEqual(info, {"ok": 1})

    def test_a_different_key_on_the_cable_is_not_logged_in_to(self):
        e = engine(host_key=self.mine.line, key=self.keyfile, wifi=True, wifi_host="192.168.0.100")
        self.now = self.other                      # something else answers at the cable's address
        with self.assertRaises(core.UnknownTablet) as c:
            e.open_tablet()
        self.assertEqual((c.exception.key, c.exception.known), (self.other.line, True))
        self.assertEqual(self.other.log, [])       # no login key was offered, no command sent
        self.assertEqual(e.cfg["host_key"], self.mine.line)
        self.assertEqual(e.saves, [])

    def test_first_cable_connection_pins(self):
        e = engine(host_key="", key=self.keyfile)
        tab, _ = e.open_tablet()
        tab.close()
        self.assertEqual(e.cfg["host_key"], self.mine.line)
        self.assertEqual(len(e.saves), 1)

    def test_no_first_pairing_off_the_usb_adapter(self):
        core.usb_adapter = lambda h, bus_of=None: False   # 10.11.99.1 reached through a VPN or Wi-Fi
        e = engine(host_key="", key=self.keyfile)
        with self.assertRaises(core.UnknownTablet) as c:
            e.open_tablet()
        self.assertFalse(c.exception.known)
        self.assertEqual((self.mine.log, e.cfg["host_key"]), ([], ""))

    def test_custom_address_is_asked_about_first(self):
        e = engine(host_key="", key=self.keyfile, host="192.168.7.7")
        with self.assertRaises(core.UnknownTablet):
            e.open_tablet()
        self.assertEqual(self.mine.log, [])

    def test_only_the_app_key_is_offered(self):
        e = engine(host_key=self.mine.line, key=self.keyfile)
        e.open_tablet()[0].close()
        offered = {v for k, v in self.mine.log if k == "key"}
        self.assertEqual(offered, {paramiko.Ed25519Key.from_private_key_file(self.keyfile).get_base64()})

    def test_pair_answer(self):
        e = engine(host_key=self.mine.line, key=self.keyfile, wifi=True, wifi_host="192.168.0.100")
        self.now = self.other
        e.pair = {"key": self.other.line, "fp": core.key_fingerprint(self.other.line), "host": "10.11.99.1", "known": True}
        e.pair_answer(False)                        # Ignore: nothing changes
        self.assertEqual((e.cfg["host_key"], e.cfg["wifi_host"], e.manual_off, e.connects), (self.mine.line, "192.168.0.100", True, []))
        e.pair = {"key": self.other.line, "fp": "x", "host": "10.11.99.1", "known": True}
        e.pair_answer(True)                         # Pair: the pin moves, the old tablet's Wi-Fi details go
        self.assertEqual((e.cfg["host_key"], e.cfg["wifi"], e.cfg["wifi_host"], e.connects), (self.other.line, False, "", [1]))

    def test_pair_answer_refuses_if_the_tablet_changed_again(self):
        e = engine(host_key=self.mine.line, key=self.keyfile)
        e.pair = {"key": self.other.line, "fp": "x", "host": "10.11.99.1", "known": True}
        e.pair_answer(True)                         # but self.mine is what answers now
        self.assertEqual((e.cfg["host_key"], e.status[0], e.connects), (self.mine.line, "error", []))

    def test_password_is_not_sent_off_the_cable(self):
        for link, adapter, host in ((False, True, "10.11.99.1"), (True, False, "10.11.99.1"), (True, True, "192.168.0.9")):
            core.usb_link, core.usb_adapter = (lambda h, v=link: v), (lambda h, bus_of=None, v=adapter: v)
            e = engine(host=host)
            r = e.install_key("secret")
            self.assertFalse(r["ok"])
            self.assertIn("cable", r["text"])
        self.assertEqual(self.mine.log, [])

    def test_password_step_pins_the_tablet(self):
        real_app, real_ensure = core.APP_KEY, core.ensure_app_key
        core.APP_KEY = self.keyfile
        core.ensure_app_key = lambda: "ssh-ed25519 AAAApub rmtablet-app"
        self.addCleanup(setattr, core, "APP_KEY", real_app)
        self.addCleanup(setattr, core, "ensure_app_key", real_ensure)
        e = engine(host_key="", wifi=True, wifi_host="192.168.0.100")
        r = e.install_key("secret")
        self.assertTrue(r["ok"], r)
        self.assertEqual((e.cfg["host_key"], e.cfg["wifi"], e.cfg["wifi_host"]), (self.mine.line, False, ""))
        self.assertIn(("password", "secret"), self.mine.log)
        self.assertTrue(any(k == "exec" and "authorized_keys" in v for k, v in self.mine.log))


@unittest.skipUnless(paramiko, "paramiko not installed")
class RemoteCommands(unittest.TestCase):
    """R6: a command's stderr is read alongside its stdout."""

    def test_a_flood_on_stderr_does_not_stall_the_reader(self):
        srv = FakeTablet()
        self.addCleanup(srv.close)
        keyfile = FakeTablet._new_key()
        self.addCleanup(os.remove, keyfile)
        tab = rt.Tablet("127.0.0.1", "root", None, port=srv.port, keyfile=keyfile, host_key=srv.line)
        self.addCleanup(tab.client.close)
        got = []
        t = threading.Thread(target=lambda: got.append(tab.run("noisy")), daemon=True)
        t.start()
        t.join(20)
        self.assertFalse(t.is_alive(), "run() is stuck: stdout was waited for while stderr filled up")
        status, out, err = got[0]
        self.assertEqual((status, out, len(err)), (0, b"done", 3_000_000))


class Heartbeat(unittest.TestCase):
    """R3: over Wi-Fi the tablet hears "alive" from the PC while the session is open."""

    def test_alive_goes_out_until_the_channel_closes(self):
        sent = []
        chan = types.SimpleNamespace(closed=False, exit_status_ready=lambda: False,
                                     sendall=lambda b: sent.append(b))

        def wait(seconds):
            self.assertEqual(seconds, core.Companion.HEARTBEAT)
            if len(sent) == 3:
                chan.closed = True
        core.Companion._heartbeat(types.SimpleNamespace(HEARTBEAT=core.Companion.HEARTBEAT), chan, wait=wait)
        self.assertEqual(sent, [b"alive\n"] * 3)

    def test_a_dead_channel_ends_it_quietly(self):
        def boom(b):
            raise OSError("gone")
        chan = types.SimpleNamespace(closed=False, exit_status_ready=lambda: False, sendall=boom)
        core.Companion._heartbeat(types.SimpleNamespace(HEARTBEAT=1), chan, wait=lambda s: self.fail("waited"))


if __name__ == "__main__":
    unittest.main()
