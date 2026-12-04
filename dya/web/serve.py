"""Run the dashboard on the address configured for this host."""

import uvicorn

from dya.config import load_config


def main():
    config = load_config()
    uvicorn.run("dya.web.app:app", host=config.bind_host, port=config.bind_port, proxy_headers=False)


if __name__ == "__main__":
    main()
