"""Diagnóstico común. Solo etiquetas internas, índices y códigos numéricos."""
import os
import time
from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps


_active = ContextVar("active", default=None)


def warning(op, exc, since, attempt=1):
    run = _active.get()
    if run:
        run.warnings += 1
        run.log(exc, op=op, since=since, attempt=attempt)


class ConfiguracionInvalida(ValueError):
    pass


class HistorialInvalido(ValueError):
    pass


def required(name):
    value = os.getenv(name, "").strip()
    if not value:
        print(f"Falta la variable requerida {name}", flush=True)
        raise ConfiguracionInvalida()
    return value


class Run:
    def __init__(self):
        self.start = time.monotonic()
        self.warnings = self.errors = self.sent = self.preview = self.seed = self.generated = 0
        self.cooldowns = {}
        self.block_commit = False
        self.dry = False
        self.scope = "inicio"
        self.op = "configuracion"
        self.since = self.start

    def step(self, scope, op):
        self.scope, self.op, self.since = scope, op, time.monotonic()

    def log(self, exc=None, *, http=None, attempt=1, result="ok", since=None, op=None):
        if exc is not None:
            http = getattr(exc, "code", http)
            if http is None:
                http = getattr(getattr(exc, "response", None), "status_code", None)
            result = "error"
        kind = type(exc).__name__ if exc else ("HTTPError" if result == "error_http" else "-")
        elapsed = time.monotonic() - (self.since if since is None else since)
        print(f"destino={self.scope} operacion={op or self.op} intento={attempt} "
              f"resultado={result} error={kind} "
              f"http={http if type(http) is int else '-'} duracion_ms={elapsed*1000:.0f}",
              flush=True)

    def fail(self, exc):
        self.errors += 1
        self.log(exc)

    @contextmanager
    def isolate(self, scope, op):
        self.step(scope, op)
        initial = self.errors
        try:
            yield
        except Exception as exc:
            self.fail(exc)
        else:
            if self.errors == initial and self.op != "discord":
                self.log()


def monitored(fn):
    @wraps(fn)
    def main():
        run = Run()
        marker = _active.set(run)
        try:
            mode = os.getenv("DRY_RUN", "true").strip().lower()
            if mode not in ("true", "false"):
                print("DRY_RUN debe ser true o false")
                raise ConfiguracionInvalida()
            run.dry = mode == "true"
            fn(run)
            if run.block_commit:
                return 1
            return 20 if run.errors else 0
        except Exception as exc:
            run.fail(exc)
            return 1
        finally:
            _active.reset(marker)
            print(f"resumen dry_run={run.dry} enviados={run.sent} simulados={run.preview} "
                  f"semilla={run.seed} generados={run.generated} errores={run.errors} avisos={run.warnings} "
                  f"duracion_ms={(time.monotonic()-run.start)*1000:.0f}", flush=True)
    return main
