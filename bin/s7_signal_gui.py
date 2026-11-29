"""兼容入口：旧版 --port 表示界面端口，这里映射到 --web-port。"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from s7sim.cli import main  # noqa: E402

if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--port" in argv:
        i = argv.index("--port")
        argv[i] = "--web-port"
    main(argv)
