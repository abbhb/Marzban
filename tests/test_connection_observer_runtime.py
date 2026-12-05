"""Opt-in real-core verification using only disposable loopback connections.

Set XRAY_OBSERVER_BINARY to an Xray built with scripts/connection_observer.
No remote servers or production accounts are used.
"""

from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import socket
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

# Load the pure consumer without booting the panel or requiring its dependencies.
consumer_spec = importlib.util.spec_from_file_location(
    "connection_observations", Path(__file__).resolve().parents[1] / "app/services/node_connections.py")
consumer = importlib.util.module_from_spec(consumer_spec)
consumer_spec.loader.exec_module(consumer)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"observer-test-ok")

    def log_message(self, *args):
        pass


class IPv6HTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6


def port_for(host):
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as sock:
        sock.bind((host, 0))
        return sock.getsockname()[1]


@unittest.skipUnless(os.getenv("XRAY_OBSERVER_BINARY"), "Requires a connection-observing Xray binary")
class ConnectionObserverRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="marzban-observer-runtime-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.servers = {}
        for host, server_type in (("127.0.0.1", ThreadingHTTPServer), ("::1", IPv6HTTPServer)):
            try:
                server = server_type((host, 0), Handler)
            except OSError as error:
                self.skipTest(f"Loopback family unavailable: {error}")
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            self.servers[host] = server.server_port
        self.accounts = {name: str(uuid.uuid4()) for name in ("alice", "bob")}
        self.entries = {host: port_for(host) for host in self.servers}
        config = {
            "log": {"loglevel": "warning"},
            "inbounds": [{"tag": f"entry-{ipaddress.ip_address(host).version}",
                          "listen": host, "port": port, "protocol": "vless",
                          "settings": {"decryption": "none", "clients": [
                              {"id": credential, "email": f"{index}.{name}"}
                              for index, (name, credential) in enumerate(self.accounts.items(), 1)]}}
                         for host, port in self.entries.items()],
            "outbounds": [{"tag": "direct", "protocol": "freedom", "settings": {
                "finalRules": [{"action": "allow", "network": "tcp",
                                "ip": ["127.0.0.1/32", "::1/128"],
                                "port": ",".join(str(port) for port in self.servers.values())}]}}],
        }
        self.config = config
        self.path = self.root / "config.json"
        self.log_path = self.root / "stdout.log"
        self.log = self.log_path.open("w")
        self.addCleanup(self.log.close)
        self.start()
        self.addCleanup(self.stop)

    def start(self, probe_port=None):
        self.path.write_text(json.dumps(self.config))
        self.process = subprocess.Popen(
            [os.environ["XRAY_OBSERVER_BINARY"], "run", "-c", str(self.path)],
            env={**os.environ, "MARZBAN_TRAFFIC_DIAGNOSTICS_DIR": str(self.root / "captures")},
            stdout=self.log, stderr=subprocess.STDOUT,
        )
        for _ in range(100):
            self.assertIsNone(self.process.poll(), self.log_path.read_text())
            try:
                with socket.create_connection(("127.0.0.1", probe_port or self.entries["127.0.0.1"]), timeout=.1):
                    return
            except OSError:
                time.sleep(.03)
        self.fail("Xray did not start")

    def stop(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)

    def request(self, entry, target, name, target_port=None, *, expect_success=True):
        try:
            address = ipaddress.ip_address(target)
            destination = bytes([1 if address.version == 4 else 3]) + address.packed
        except ValueError:
            destination = b"\x02" + bytes([len(target)]) + target.encode("ascii")
        port = target_port or self.servers[target]
        header = b"\x00" + uuid.UUID(self.accounts[name]).bytes + b"\x00\x01" + port.to_bytes(2, "big") + destination
        with socket.create_connection((entry, self.entries[entry]), timeout=5) as conn:
            conn.sendall(header + b"GET / HTTP/1.0\r\nHost: localhost\r\n\r\n")
            response = b""
            while True:
                data = conn.recv(16384)
                if not data:
                    break
                response += data
        if expect_success:
            self.assertIn(b"observer-test-ok", response)
        else:
            self.assertNotIn(b"observer-test-ok", response)

    def diagnostic_command(self, *args):
        script = Path(__file__).resolve().parents[1] / "scripts/connection_observer/traffic_diagnostics.py"
        return subprocess.run(
            [sys.executable, str(script), "--directory", str(self.root / "captures"), *args],
            capture_output=True, text=True, check=True, timeout=12,
        ).stdout

    def check_udp_over_socks(self, socks_port, echo):
        host = "127.0.0.1"
        target = echo.getsockname()
        payload = b"hy2-udp-fixture"
        with (socket.create_connection((host, socks_port), timeout=5) as control,
              control.makefile("rb") as reply,
              socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client):
            control.sendall(b"\x05\x01\x00")
            self.assertEqual(b"\x05\x00", reply.read(2))
            control.sendall(b"\x05\x03\x00\x01" + socket.inet_aton(host) + b"\x00\x00")
            self.assertEqual(b"\x05\x00\x00\x01", reply.read(4))
            udp_ip, udp_port = struct.unpack("!4sH", reply.read(6))
            packet = b"\x00\x00\x00\x01" + socket.inet_aton(host) + struct.pack("!H", target[1]) + payload
            client.settimeout(5)
            client.sendto(packet, (socket.inet_ntoa(udp_ip), udp_port))
            body, sender = echo.recvfrom(1024)
            self.assertEqual(payload, body)
            echo.sendto(body, sender)
            self.assertTrue(client.recv(1024).endswith(payload))

    @unittest.skipUnless(os.getenv("XRAY_TRAFFIC_DIAGNOSTICS"), "Requires an Xray build with traffic diagnostics")
    def test_full_per_user_captures_are_independent_of_stdout_and_survive_restart(self):
        host = "127.0.0.1"
        self.stop()
        self.config["log"]["access"] = "none"
        refused_port = port_for(host)
        payload = b"udp-payload-stays-private"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as echo:
            echo.bind((host, 0))
            echo.settimeout(5)
            udp_port = echo.getsockname()[1]
            self.config["outbounds"][0]["settings"]["finalRules"].append({
                "action": "allow", "network": "udp,tcp", "ip": ["127.0.0.1/32"],
                "port": f"{udp_port},{refused_port}",
            })
            self.config["routing"] = {"rules": [{
                "type": "field", "inboundTag": ["entry-4"], "outboundTag": "direct",
                "ruleTag": "loopback-match",
            }]}
            self.start()
            self.request(host, host, "bob")
            self.assertFalse((self.root / "captures/2").exists())
            states = [json.loads(self.diagnostic_command("start", identity, "--node", "fixture"))
                      for identity in ("1.alice", "2.bob")]
            self.assertTrue(all(state["state"] == "recording" for state in states), states)
            with ThreadPoolExecutor(max_workers=2) as pool:
                requests = [pool.submit(self.request, host, host, name) for name in ("alice", "bob")]
                for request in requests:
                    request.result()
            self.request(host, host, "alice", target_port=refused_port, expect_success=False)

            header = b"\x00" + uuid.UUID(self.accounts["alice"]).bytes + b"\x00\x02"
            frame = header + struct.pack("!HB", udp_port, 1) + socket.inet_aton(host)
            with socket.create_connection((host, self.entries[host]), timeout=5) as client:
                client.sendall(frame + struct.pack("!H", len(payload)) + payload)
                body, sender = echo.recvfrom(1024)
                self.assertEqual(payload, body)
                echo.sendto(body, sender)
                with client.makefile("rb") as response:
                    self.assertEqual(b"\x00\x00" + struct.pack("!H", len(payload)) + payload,
                                     response.read(len(payload) + 4))

        self.stop()
        self.start()
        alice_log = Path(states[0]["file"])
        for _ in range(50):
            if '"capture_resumed"' in alice_log.read_text():
                break
            time.sleep(.1)
        else:
            self.fail("Capture did not resume after restarting Xray")
        self.request(host, "::1", "alice")
        self.assertEqual("stopped", json.loads(self.diagnostic_command("stop", "1.alice"))["state"])
        self.request(host, host, "alice")
        self.request(host, host, "bob")
        self.assertEqual("stopped", json.loads(self.diagnostic_command("stop", "2.bob"))["state"])
        captured = {}
        for identity, state in zip(("1.alice", "2.bob"), states):
            output = self.root / f"{identity}.jsonl"
            self.diagnostic_command("export", identity, "--output", str(output))
            source = Path(state["file"])
            self.assertEqual(source.read_bytes(), output.read_bytes())
            self.assertEqual(0o600, output.stat().st_mode & 0o777)
            text = output.read_text()
            self.assertNotIn(payload.decode(), text)
            for credential in self.accounts.values():
                self.assertNotIn(credential, text)
            events = [json.loads(line) for line in text.splitlines()]
            self.assertEqual({identity}, {event["identity"] for event in events})
            self.assertEqual({"fixture"}, {event["node"] for event in events})
            self.assertEqual("capture_started", events[0]["event"])
            self.assertEqual(("capture_finished", "stopped"), (events[-1]["event"], events[-1]["outcome"]))
            requests = {event["request_id"]: event for event in events if event["event"] == "request"}
            self.assertEqual(4 if identity == "1.alice" else 2, len(requests))
            for request in requests.values():
                self.assertEqual("routed", request["outcome"])
                self.assertEqual("loopback-match", request["rule"])
                self.assertEqual("direct", request["outbound"])
            for event in events:
                if event["event"] in ("dial", "outbound_error", "udp_send", "udp_reply"):
                    self.assertIn(event["request_id"], requests)
            captured[identity] = events
        alice = captured["1.alice"]
        self.assertTrue(any(e.get("dial_network") == "udp" and e.get("outcome") == "socket_opened" for e in alice))
        for kind, outcome in (("udp_send", "sent"), ("udp_reply", "received")):
            packets = [e for e in alice if e["event"] == kind]
            self.assertEqual([(outcome, f"{host}:{udp_port}", len(payload))],
                             [(e["outcome"], e["remote"], e["datagram_bytes"]) for e in packets])
        self.assertTrue(any(e.get("error_kind") == "connection_refused" for e in alice))
        self.assertTrue(any(e.get("remote_family") == "IPv6" for e in alice))

    def events(self, expected):
        for _ in range(100):
            rows = [json.loads(line[len("MZCONN "):]) for line in self.log_path.read_text().splitlines() if line.startswith("MZCONN ")]
            rows = [row for row in rows if row.get("event") == "dial"]
            if len(rows) >= expected:
                observations = consumer.ConnectionObservations()
                observations.feed(self.log_path.read_text())
                records = {row["id"]: row for row in observations.records if row["evidence"] == "socket"}
                self.assertEqual({row["id"] for row in rows}, set(records))
                for row in rows:
                    record = records[row["id"]]
                    self.assertEqual(row["user"], record["identity"])
                    self.assertEqual(row["network"].lower(), record["network"])
                    self.assertEqual(consumer.endpoint(row["remote"])[1], record["egress_family"])
                return rows
            time.sleep(.02)
        self.fail("Missing actual dial observations")

    def test_real_ipv4_ipv6_cross_family_paths(self):
        for entry in self.entries:
            for target in self.servers:
                self.request(entry, target, "alice")
        rows = self.events(4)
        self.assertEqual(4, len(rows))
        expected = {(incoming, outgoing) for incoming in ("tcp:127.0.0.1:", "tcp:[::1]:") for outgoing in ("127.0.0.1:", "[::1]:")}
        actual = set()
        for row in rows:
            self.assertEqual("1.alice", row["user"])
            self.assertEqual("direct", row["outbound"])
            actual.add((next(prefix for prefix, _ in expected if row["source"].startswith(prefix)),
                        next(prefix for _, prefix in expected if row["remote"].startswith(prefix))))
        self.assertEqual(expected, actual)

    def test_concurrent_users_same_destination_remain_distinct(self):
        tasks = [(entry, target, name) for entry in self.entries for target in self.servers for name in self.accounts]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda args: self.request(*args), tasks))
        rows = self.events(len(tasks))
        self.assertEqual(len(tasks), len(rows))
        self.assertEqual({"1.alice": 4, "2.bob": 4}, {identity: sum(row["user"] == identity for row in rows) for identity in ("1.alice", "2.bob")})
        self.assertEqual(len(rows), len({row["id"] for row in rows}))

    def test_ipv6_preference_records_only_the_successful_ipv4_fallback(self):
        self.stop()
        self.config["dns"] = {"hosts": {"observer.test": ["::1", "127.0.0.1"]}}
        self.config["outbounds"][0]["streamSettings"] = {"sockopt": {
            "domainStrategy": "ForceIP", "happyEyeballs": {
                "tryDelayMs": 40, "prioritizeIPv6": True, "interleave": 1, "maxConcurrentTry": 2}}}
        self.start()
        self.request("127.0.0.1", "observer.test", "alice", self.servers["127.0.0.1"])
        rows = self.events(1)
        self.assertEqual(1, len(rows))
        self.assertTrue(rows[0]["remote"].startswith("127.0.0.1:"))
        self.assertTrue(rows[0]["target"].startswith("tcp:observer.test:"))

    @unittest.skipUnless(shutil.which("curl") and shutil.which("openssl"), "Requires curl and openssl")
    def test_xhttp_and_hysteria2_preserve_user_context_at_actual_egress(self):
        from tests.test_node_egress_runtime import streams
        self.stop()
        binary = os.environ["XRAY_OBSERVER_BINARY"]
        subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "ec",
                        "-pkeyopt", "ec_paramgen_curve:P-256", "-days", "1", "-keyout", str(self.root / "key.pem"),
                        "-out", str(self.root / "cert.pem"), "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
        for transport in ("xhttp", "hysteria2"):
            with self.subTest(transport=transport):
                self.log.seek(0); self.log.truncate()
                server_stream, client_stream = streams(transport, binary, self.root)
                hy2 = transport == "hysteria2"
                protocol = "hysteria" if hy2 else "vless"
                credential = self.accounts["alice"]
                if hy2:
                    accounts = [{"auth": credential, "email": "1.alice"}]
                    server_settings = {"version": 2, "clients": accounts}
                    server_stream["hysteriaSettings"] = {"version": 2}
                    client_stream["hysteriaSettings"] = {"version": 2, "auth": credential}
                    client_settings = {"address": "127.0.0.1", "port": self.entries["127.0.0.1"], "version": 2}
                else:
                    server_settings = {"decryption": "none", "clients": [{"id": credential, "email": "1.alice"}]}
                    client_settings = {"vnext": [{"address": "127.0.0.1", "port": self.entries["127.0.0.1"],
                                                  "users": [{"id": credential, "encryption": "none"}]}]}
                socks_port = port_for("127.0.0.1")
                self.config["inbounds"] = [
                    {"tag": "landing", "listen": "127.0.0.1", "port": self.entries["127.0.0.1"],
                     "protocol": protocol, "settings": server_settings, "streamSettings": server_stream},
                    {"tag": "socks", "listen": "127.0.0.1", "port": socks_port, "protocol": "socks",
                     "settings": {"udp": hy2}},
                ]
                self.config["outbounds"] = [self.config["outbounds"][0],
                    {"tag": "uplink", "protocol": protocol, "settings": client_settings, "streamSettings": client_stream}]
                self.config["routing"] = {"rules": [{"type": "field", "inboundTag": ["socks"], "outboundTag": "uplink"}]}
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as echo:
                    echo.bind(("127.0.0.1", 0))
                    echo.settimeout(5)
                    udp_port = echo.getsockname()[1]
                    self.config["outbounds"][0]["settings"]["finalRules"].append({
                        "action": "allow", "network": "udp", "ip": ["127.0.0.1/32"], "port": udp_port,
                    })
                    self.start(probe_port=socks_port)
                    try:
                        for target, port in self.servers.items():
                            url = f"http://{'[' + target + ']' if ':' in target else target}:{port}/"
                            result = subprocess.check_output(["curl", "--disable", "--noproxy", "", "--fail", "--silent", "--show-error",
                                                              "--max-time", "5", "--socks5-hostname", f"127.0.0.1:{socks_port}", url], text=True)
                            self.assertEqual("observer-test-ok", result)
                        rows = self.events(2)
                        self.assertEqual(2, len(rows))
                        self.assertTrue(all(row["user"] == "1.alice" and row["inbound"] == "landing" for row in rows))
                        self.assertTrue(any(row["remote"].startswith("127.0.0.1:") for row in rows))
                        self.assertTrue(any(row["remote"].startswith("[::1]:") for row in rows))
                        if hy2 and os.getenv("XRAY_TRAFFIC_DIAGNOSTICS"):
                            state = json.loads(self.diagnostic_command("start", "1.alice", "--node", "hy2-fixture"))
                            self.assertEqual("recording", state["state"], state)
                            self.check_udp_over_socks(socks_port, echo)
                            self.assertEqual("stopped", json.loads(self.diagnostic_command("stop", "1.alice"))["state"])
                            events = [json.loads(line) for line in Path(state["file"]).read_text().splitlines()]
                            self.assertTrue(any(row["event"] == "request" and row["network"] == "udp"
                                                and row["target"] == f"udp:127.0.0.1:{udp_port}" for row in events))
                            for kind in ("udp_send", "udp_reply"):
                                self.assertTrue(any(row["event"] == kind and row["identity"] == "1.alice"
                                                    and row["inbound"] == "landing" for row in events))
                    finally:
                        self.stop()


if __name__ == "__main__":
    unittest.main()
