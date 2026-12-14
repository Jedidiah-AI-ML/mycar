"""Local stand-ins for a browser push service and a mail server (the Phase 6 gate).

- `FakePushService`: an HTTP server that receives real web pushes from the API (VAPID-signed,
  aes128gcm-encrypted) and **decrypts** them with the subscription keys it handed out, just
  as a browser would. So the gate checks the real push path end to end, except the relay
  through Google or Mozilla.
- `FakeMailServer`: a minimal plain SMTP server (EHLO, AUTH, MAIL, RCPT, DATA) that keeps
  each message. The API talks to it with SMTP_STARTTLS=false.
Both run in background threads and record the wall-clock time each message arrives.
"""

import asyncio
import base64
import email
import os
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@dataclass
class Push:
    name: str  # which subscription (one per test user)
    at: float  # time.time() on arrival
    vapid: bool  # signed with VAPID
    payload: dict | None  # decrypted


@dataclass
class FakePushService:
    port: int = 0
    pushes: list[Push] = field(default_factory=list)
    keys: dict[str, tuple] = field(default_factory=dict)  # name -> (private key, auth secret)

    def subscription(self, name: str) -> dict:
        """A browser-style subscription for `name` (what PushSubscription.toJSON() gives)."""
        key = ec.generate_private_key(ec.SECP256R1())
        auth = os.urandom(16)
        self.keys[name] = (key, auth)
        pub = key.public_key().public_bytes(serialization.Encoding.X962,
                                            serialization.PublicFormat.UncompressedPoint)  # fmt: skip
        return {"endpoint": f"http://127.0.0.1:{self.port}/push/{name}",
                "keys": {"p256dh": b64url(pub), "auth": b64url(auth)}}  # fmt: skip

    def start(self) -> "FakePushService":
        svc = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server's naming
                import json

                import http_ece

                name = self.path.rsplit("/", 1)[-1]
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                payload = None
                if name in svc.keys:
                    key, auth = svc.keys[name]
                    try:
                        raw = http_ece.decrypt(body, private_key=key, auth_secret=auth,
                                               version="aes128gcm")  # fmt: skip
                        payload = json.loads(raw)
                    except Exception:  # noqa: BLE001 - recorded as undecryptable
                        payload = None
                vapid = (self.headers.get("Authorization") or "").startswith("vapid ")
                svc.pushes.append(Push(name, time.time(), vapid, payload))
                self.send_response(201)
                self.end_headers()

            def log_message(self, *a):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self._server.shutdown()


@dataclass
class Mail:
    to: list[str]
    subject: str
    body: str
    at: float


@dataclass
class FakeMailServer:
    port: int = 0
    mails: list[Mail] = field(default_factory=list)

    async def _client(self, reader, writer):
        def say(line: str):
            writer.write((line + "\r\n").encode())

        say("220 fake-smtp ready")
        rcpt: list[str] = []
        while line := (await reader.readline()).decode(errors="replace").rstrip("\r\n"):
            cmd = line.upper()
            if cmd.startswith(("EHLO", "HELO")):
                writer.write(b"250-fake-smtp\r\n250 AUTH PLAIN LOGIN\r\n")
            elif cmd.startswith("AUTH PLAIN"):
                say("235 ok")
            elif cmd.startswith("AUTH LOGIN"):
                say("334 VXNlcm5hbWU6")
                await reader.readline()
                say("334 UGFzc3dvcmQ6")
                await reader.readline()
                say("235 ok")
            elif cmd.startswith("MAIL FROM"):
                rcpt = []
                say("250 ok")
            elif cmd.startswith("RCPT TO"):
                rcpt.append(line.split(":", 1)[1].strip().strip("<>"))
                say("250 ok")
            elif cmd == "DATA":
                say("354 end with .")
                lines = []
                while (d := (await reader.readline()).decode(errors="replace")) not in (".\r\n", ".\n", ""):
                    lines.append(d[1:] if d.startswith("..") else d)
                msg = email.message_from_string("".join(lines))
                body = msg.get_payload(decode=True)
                text = body.decode(errors="replace") if isinstance(body, bytes) else str(msg.get_payload())
                subject = " ".join((msg["Subject"] or "").split())  # unfold long headers
                self.mails.append(Mail(rcpt, subject, text, time.time()))
                say("250 queued")
            elif cmd == "QUIT":
                say("221 bye")
                break
            else:
                say("250 ok")
            await writer.drain()
        writer.close()

    def start(self) -> "FakeMailServer":
        ready = threading.Event()

        def run():
            loop = asyncio.new_event_loop()
            server = loop.run_until_complete(asyncio.start_server(self._client, "127.0.0.1", self.port))
            self.port = server.sockets[0].getsockname()[1]
            self._loop = loop
            ready.set()
            loop.run_forever()

        threading.Thread(target=run, daemon=True).start()
        ready.wait(10)
        return self

    def stop(self) -> None:
        self._loop.call_soon_threadsafe(self._loop.stop)
