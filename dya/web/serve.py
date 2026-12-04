"""Run the dashboard on the address configured for this host."""

import uvicorn

from dya.config import load_config


def main():
    config = load_config()
    # 只信任本机 cloudflared 转发来的 X-Forwarded-Proto / X-Forwarded-For
    uvicorn.run("dya.web.app:app", host=config.bind_host, port=config.bind_port,
                proxy_headers=True, forwarded_allow_ips="127.0.0.1", server_header=False)


if __name__ == "__main__":
    main()
