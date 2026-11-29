"""兼容入口：已迁移到 s7sim 包，参数 --port 仍表示 S7 端口。"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from s7sim.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
