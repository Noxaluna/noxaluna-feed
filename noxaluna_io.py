import http.client
import json
import math
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import urllib.parse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from noxaluna_runtime import HistorialInvalido, _active


def atomic(path, text):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def save(path, data):
    atomic(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


def load(path, kind, mandatory=False):
    path = Path(path)
    if not path.exists():
        if mandatory and os.getenv("INIT_HISTORY") != "true":
            raise HistorialInvalido()
        return kind()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, kind):
        raise HistorialInvalido()
    return data


def delay(value, attempt):
    if value is None:
        return (2, 5, 10)[attempt-1]
    try:
        seconds = float(value)
    except ValueError:
        seconds = (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
    if not math.isfinite(seconds):
        raise ValueError()
    return max(0.1, seconds)


def available(url):
    run = _active.get()
    host = urllib.parse.urlsplit(url).hostname
    if not host or (run and run.cooldowns.get(host, 0) > time.monotonic()):
        raise ValueError()


def pause_host(url, seconds):
    run = _active.get()
    if run:
        run.cooldowns[urllib.parse.urlsplit(url).hostname] = time.monotonic() + seconds


def read(url, headers, timeout=15, limit=8000000, decode=None, op="lectura"):
    run = _active.get()
    if not url.startswith(("http://", "https://")):
        raise ValueError()
    available(url)
    for attempt in range(1, 4):
        start = time.monotonic()
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as response:
                if response.status != 200:
                    raise ValueError()
                data = response.read(limit+1)
                if not data or len(data) > limit:
                    raise ValueError()
                return decode(data) if decode else data
        except (OSError, ValueError, EOFError, http.client.HTTPException) as exc:
            status = getattr(exc, "code", None)
            if run:
                run.log(exc, since=start, attempt=attempt, op=op)
            if status and status not in (408, 429, 500, 502, 503, 504):
                raise
            wait = delay((getattr(exc, "headers", None) or {}).get("Retry-After"), attempt)
            if wait > 60 or attempt == 3:
                if status == 429:
                    pause_host(url, wait)
                raise
            time.sleep(wait)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post(url, token, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bot {token}", "Content-Type": "application/json",
                 "User-Agent": "NoxalunaBot/1.0"})
    try:
        response = urllib.request.build_opener(NoRedirect).open(req, timeout=20)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        try:
            body = json.loads(response.read(65536))
        except ValueError:
            body = {}
        return response.status, response.headers, body if isinstance(body, dict) else {}


class StopWrites(Exception):
    pass


class Delivery:
    """Reserva por destino antes del POST. Solo se retira al resolver el envío."""
    def __init__(self, run, component, token):
        self.run, self.component, self.token = run, component, token
        self.path = Path("pendientes_discord.json")
        self.pending = load(self.path, dict)
        if any(not k.isdigit() or not isinstance(v, dict) or not isinstance(v.get("clave"), str)
               or not v["clave"] for k, v in self.pending.items()):
            raise HistorialInvalido()
        self.blocked = set(self.pending)
        for _ in self.pending:
            run.step(component, "revisar_pendiente")
            run.errors += 1
            run.log(result="confirmacion_incierta")
        self.stop = False

    def checkpoint(self):
        save(self.path, self.pending)
        if os.getenv("NOX_GIT") == "true":
            try:
                subprocess.run(["bash", ".github/guardar.sh", self.component],
                    cwd=Path(__file__).resolve().parent, check=True, timeout=100,
                    env={k:v for k,v in os.environ.items()
                         if k not in {"DISCORD_BOT_TOKEN", "FEEDS_JSON", "CURATOR_IDS"}})
            except Exception as exc:
                self.stop = True
                raise StopWrites() from exc

    def send(self, dest, key, payload, confirmed):
        run = self.run
        run.step(run.scope, "discord")
        if self.stop or dest in self.blocked:
            return False
        if dest in self.pending:
            self.blocked.add(dest)
            run.errors += 1
            run.log(result="revisar_pendiente")
            return False
        if not dest.isdigit() or len(payload["content"]) > 2000:
            raise ValueError()
        for embed in payload["embeds"]:
            if len(embed["title"]) > 256 or any(len(f["value"]) > 1024 for f in embed.get("fields", [])):
                raise ValueError()
        if run.dry:
            run.preview += 1
            run.log(result="simulado")
            return True
        self.pending[dest] = dict(clave=key, fecha=datetime.now(timezone.utc).isoformat())
        self.checkpoint()
        url = f"https://discord.com/api/v10/channels/{dest}/messages"
        for attempt in range(1, 4):
            start = time.monotonic()
            try:
                code, headers, body = post(url, self.token, payload)
            except Exception:
                self.blocked.add(dest)
                raise
            if code == 200 and str(body.get("id", "")).isdigit() and str(body.get("channel_id")) == dest:
                run.sent += 1
                run.log(http=code, attempt=attempt, since=start)
                try:
                    confirmed(str(body["id"]))
                except Exception:
                    self.stop = True
                    raise
                success = True
                break
            run.log(http=code, result="error_http", attempt=attempt, since=start)
            if code == 429:
                try:
                    wait = delay(headers.get("Retry-After", body.get("retry_after")), attempt)
                except (TypeError, ValueError, OverflowError):
                    self.stop = True
                    raise
                if attempt < 3 and wait <= 60:
                    time.sleep(wait)
                    continue
                self.stop = bool(body.get("global") or headers.get("X-RateLimit-Global"))
            run.errors += 1
            if code == 401:
                self.stop = True
            if code != 400:
                self.blocked.add(dest)
            if code not in (400, 401, 403, 404, 429):
                run.log(result="confirmacion_incierta")
                return False
            success = False
            break
        del self.pending[dest]
        try:
            self.checkpoint()
        except Exception:
            self.stop = True
            raise
        return success
