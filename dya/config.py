"""Configuration shared by the nightly runner and the web app."""

import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import time
from decimal import Decimal
from pathlib import Path


DEFAULT_KEYWORDS = ("高中学习方法", "错题本", "高考提分", "高三逆袭", "学习效率")
DEFAULT_HOSTS = ("127.0.0.1", "localhost")


@dataclass(frozen=True)
class Config:
    db_path: Path = Path("~/.local/share/dya/dya.db").expanduser()
    cli_path: Path = Path("~/.local/bin/douyin-open-cli").expanduser()
    keywords: tuple[str, ...] = DEFAULT_KEYWORDS
    run_time: str = "03:00"
    daily_limit: int = 10
    budget_cny: Decimal = Decimal("1")
    account_profile: str = "高中学习类口播号，关注可验证的学习方法和学生的真实困难。"
    llm_model: str = "deepseek-flash"
    llm_base_url: str = "https://api.deepseek.com"
    llm_input_rate: Decimal = Decimal("2")
    llm_cached_rate: Decimal = Decimal("0.04")
    llm_output_rate: Decimal = Decimal("8")
    llm_api_key: str = field(default="", repr=False)
    web_secret: str = field(default="", repr=False)
    bind_host: str = "127.0.0.1"   # 公网访问经 Cloudflare Tunnel 转发到本机，不直接监听公网
    bind_port: int = 8787
    allowed_hosts: tuple[str, ...] = DEFAULT_HOSTS
    web_password_hash: str = field(default="", repr=False)
    session_days: int = 30


def load_config(path: Path | None = None) -> Config:
    defaults = Config()
    path = path or Path(os.getenv("DYA_CONFIG", "~/.config/dya/config.toml")).expanduser()
    values = tomllib.loads(path.read_text()) if path.exists() else {}

    def get(key):
        return os.getenv(f"DYA_{key.upper()}", values.get(key, getattr(defaults, key)))

    keywords = get("keywords")
    if isinstance(keywords, str):
        keywords = keywords.split(",")
    configured_hosts = get("allowed_hosts")
    if isinstance(configured_hosts, str):
        configured_hosts = configured_hosts.split(",")
    allowed_hosts = tuple(dict.fromkeys(host.strip().lower() for host in configured_hosts))
    if not allowed_hosts or any(not re.fullmatch(r"(\*\.)?[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host)
                                for host in allowed_hosts):
        raise ValueError("allowed_hosts must contain hostnames, IPv4 addresses or *.suffix")
    bind_port = int(get("bind_port"))
    if not 1 <= bind_port <= 65535:
        raise ValueError("bind_port must be 1–65535")
    run_time = time.fromisoformat(str(get("run_time")))
    if run_time.tzinfo is not None:
        raise ValueError("run_time must be a Beijing wall-clock time")
    budget = Decimal(str(get("budget_cny")))
    limit = int(get("daily_limit"))
    rates = tuple(Decimal(str(get(key))) for key in (
        "llm_input_rate", "llm_cached_rate", "llm_output_rate"
    ))
    if not 1 <= limit <= 10 or not budget.is_finite() or budget < 0:
        raise ValueError("daily_limit must be 1–10 and budget_cny must be finite and nonnegative")
    if any(not rate.is_finite() or rate < 0 for rate in rates) or rates[1] > rates[0]:
        raise ValueError("invalid LLM prices")
    return Config(
        db_path=Path(get("db_path")).expanduser(),
        cli_path=Path(get("cli_path")).expanduser(),
        keywords=tuple(dict.fromkeys(k.strip() for k in keywords if k.strip())),
        run_time=run_time.strftime("%H:%M"),
        daily_limit=limit,
        budget_cny=budget,
        account_profile=str(get("account_profile")),
        llm_model=str(get("llm_model")),
        llm_base_url=str(get("llm_base_url")),
        llm_input_rate=rates[0],
        llm_cached_rate=rates[1],
        llm_output_rate=rates[2],
        llm_api_key=os.getenv("DEEPSEEK_API_KEY", str(get("llm_api_key"))),
        web_secret=str(get("web_secret")),
        bind_host=str(get("bind_host")),
        bind_port=bind_port,
        allowed_hosts=allowed_hosts,
        web_password_hash=str(get("web_password_hash")),
        session_days=int(get("session_days")),
    )
