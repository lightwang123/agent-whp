"""应用启动入口（python -m app）。

Windows 下新版 uvicorn 默认使用 ProactorEventLoop，而 psycopg 的异步连接池不支持它；
这里在 Windows 上固定使用 SelectorEventLoop，Linux/macOS 保持 uvicorn 默认行为。
"""

import asyncio
import os
import sys

from uvicorn.config import Config
from uvicorn.server import Server


class _Config(Config):
    def get_loop_factory(self):
        if sys.platform == "win32":
            return asyncio.SelectorEventLoop
        return super().get_loop_factory()


def main() -> None:
    host = os.environ.get("LGCHAT_HOST", "127.0.0.1")
    port = int(os.environ.get("LGCHAT_PORT", "8010"))
    Server(_Config("app.main:app", host=host, port=port)).run()


if __name__ == "__main__":
    main()
