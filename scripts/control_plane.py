"""Operator console for dedicated instances.

  python scripts/control_plane.py init [--reset]      # create the operator login (password printed ONCE)
  python scripts/control_plane.py run [--port 8900]   # serve the console on http://127.0.0.1:8900
Binds to 127.0.0.1 by default; to expose it, put it behind your own TLS reverse proxy and VPN/IP allow-list and set
CP_SECURE_COOKIES=1. It is a separate service from every customer instance.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "control-plane")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["init", "run"])
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8900)
    a = ap.parse_args(argv)
    import cp_app as cp
    if a.cmd == "init":
        pw = cp.init_admin(a.reset)
        print("Operator login already exists (use --reset to replace it)." if pw is None
              else f"Operator login created.\n  user: operator\n  password: {pw}\nStore it now; it is not shown again.")
        return 0
    import uvicorn
    uvicorn.run(cp.app, host=a.host, port=a.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
