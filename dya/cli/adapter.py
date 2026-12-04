import json
import re
import subprocess
import time
from pathlib import Path
from typing import Protocol

from dya.cli.allowlist import check


REMOVED_PREFIX = "CLI_COMMAND_REMOVED:"
REMOVED_CODE = re.compile(r"CLI_COMMAND_REMOVED:[a-z-]+(?: [a-z-]+)?")
UNKNOWN_COMMAND = re.compile(r"^(?:error:\s*)?unknown command\b", re.IGNORECASE | re.MULTILINE)


class CliError(RuntimeError):
    def __init__(self, code: str, log_id: str = "", retryable: bool = False):
        self.code = code if isinstance(code, str) and len(code) <= 96 and REMOVED_CODE.fullmatch(code) else (
            self._safe(code, "CLI_ERROR")
        )
        self.log_id = self._safe(log_id, "")
        self.retryable = retryable
        super().__init__(f"{self.code} [{self.log_id}]" if self.log_id else self.code)

    @staticmethod
    def _safe(value, default):
        tag = str(value)
        return tag if re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", tag) else default


class CliAdapter(Protocol):
    def run(self, *args: str) -> dict: ...


def removed_command(args):
    return CliError(REMOVED_PREFIX + " ".join(args[:2]))


def unknown_command(*messages):
    return any(isinstance(message, str) and UNKNOWN_COMMAND.search(message) for message in messages)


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
        if unknown_command(error.get("message"), envelope.get("err_msg")):
            raise removed_command(args)
        code = error.get("code") or (business_code if business_code else "CLI_ERROR")
        found = re.search(r"err_no=(\d{5,9})", str(error.get("message") or ""))
        if code == "API_ERROR" and found:
            code = f"API_ERROR_{found[1]}"  # 保留业务码，便于区分"已下线 / 只能查自己"等永久限制
        raise CliError(code, error.get("log_id") or envelope.get("log_id") or "", bool(error.get("retryable")))
    if args[:1] == ("auth",):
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
        if response.returncode and unknown_command(response.stderr, response.stdout):
            raise removed_command(args)
        if args == ("--version",) and response.returncode == 0:
            return {"version": response.stdout.strip()}
        try:
            document = json.loads(response.stdout)
        except ValueError as exc:
            raise CliError("CLI_INVALID_JSON") from exc
        return unpack(document, args, response.returncode)
