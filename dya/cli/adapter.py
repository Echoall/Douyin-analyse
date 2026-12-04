import json
import re
import subprocess
import time
from pathlib import Path
from typing import Protocol

from dya.cli.allowlist import check


class CliError(RuntimeError):
    def __init__(self, code: str, log_id: str = "", retryable: bool = False):
        self.code = self._safe(code, "CLI_ERROR")
        self.log_id = self._safe(log_id, "")
        self.retryable = retryable
        super().__init__(f"{self.code} [{self.log_id}]" if self.log_id else self.code)

    @staticmethod
    def _safe(value, default):
        tag = str(value)
        return tag if re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", tag) else default


class CliAdapter(Protocol):
    def run(self, *args: str) -> dict: ...


def unpack(response: dict, args: tuple[str, ...], returncode: int = 0) -> dict:
    if not isinstance(response, dict):
        raise CliError("CLI_INVALID_JSON")
    envelope = response.get("data")
    if not isinstance(envelope, dict):
        envelope = {}
    error = response.get("error")
    if not isinstance(error, dict):
        error = {}
    business_code = envelope.get("err_no", 0)
    if returncode or response.get("ok") is not True or str(business_code) != "0":
        raise CliError(
            error.get("code") or (business_code if business_code else "CLI_ERROR"),
            error.get("log_id") or envelope.get("log_id") or "",
            bool(error.get("retryable")),
        )
    if args == ("auth", "status"):
        return envelope
    body = envelope.get("data")
    if not isinstance(body, dict):
        raise CliError("CLI_INVALID_SHAPE", envelope.get("log_id") or "")
    return body


class RealCli:
    def __init__(self, executable: Path, timeout: float = 60, limit: int = 150, on_call=None):
        self.executable = executable
        self.timeout = timeout
        self.limit = limit
        self.count = 0
        self.last_started = float("-inf")
        self.on_call = on_call

    def run(self, *args: str) -> dict:
        check(args)
        if self.count >= self.limit:
            raise CliError("CLI_CALL_LIMIT")
        if self.on_call:
            self.on_call()
        time.sleep(max(0, 1 - (time.monotonic() - self.last_started)))
        self.last_started = time.monotonic()
        self.count += 1
        try:
            response = subprocess.run(
                [str(self.executable), *args],
                capture_output=True, encoding="utf-8", errors="replace", timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise CliError("CLI_TIMEOUT", retryable=True) from exc
        except OSError as exc:
            raise CliError("CLI_UNAVAILABLE") from exc
        if args == ("--version",) and response.returncode == 0:
            return {"version": response.stdout.strip()}
        try:
            document = json.loads(response.stdout)
        except ValueError as exc:
            raise CliError("CLI_INVALID_JSON") from exc
        return unpack(document, args, response.returncode)
