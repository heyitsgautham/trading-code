"""bt CLI: run configs, browse the registry.

bt run <config.yaml> [--force]
bt runs list [-n 50]
bt runs search <term>
bt runs show <id>
bt runs compare <id> <id>
"""

import argparse
import json
import logging
import sys


def _print_rows(rows, header):
    if not rows:
        print("(none)")
        return
    widths = [max(len(str(h)), max(len(str(r[i])) for r in rows)) for i, h in enumerate(header)]
    print("  ".join(str(h).ljust(w) for h, w in zip(header, widths)))
    for r in rows:
        print("  ".join(str(c if c is not None else "—").ljust(w) for c, w in zip(r, widths)))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bt")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run")
    r.add_argument("config")
    r.add_argument("--force", action="store_true")

    w = sub.add_parser("wf")
    w.add_argument("config")
    w.add_argument("--force", action="store_true")

    sub.add_parser("web")

    runs = sub.add_parser("runs")
    rsub = runs.add_subparsers(dest="rcmd", required=True)
    ls = rsub.add_parser("list")
    ls.add_argument("-n", type=int, default=50)
    se = rsub.add_parser("search")
    se.add_argument("term")
    sh = rsub.add_parser("show")
    sh.add_argument("id", type=int)
    cp = rsub.add_parser("compare")
    cp.add_argument("a", type=int)
    cp.add_argument("b", type=int)

    a = ap.parse_args(argv)
    # engine progress goes through logging; bare messages keep the CLI output
    # exactly as it was when the engine printed
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    from . import registry

    if a.cmd == "run":
        from .runner import run

        run(a.config, force=a.force)
    elif a.cmd == "wf":
        from .walkforward import run_wf

        run_wf(a.config, force=a.force)
    elif a.cmd == "web":
        from .webui import main as web_main

        web_main()
    elif a.rcmd == "list":
        _print_rows(
            registry.list_runs(a.n),
            ["id", "ts", "name", "trades", "net_bps", "pf", "tstat", "oos_bps", "valid", "hash"],
        )
    elif a.rcmd == "search":
        _print_rows(
            registry.search(a.term), ["id", "ts", "name", "trades", "net_bps", "pf", "valid"]
        )
    elif a.rcmd == "show":
        row = registry.get(a.id)
        if not row:
            sys.exit(f"no run #{a.id}")
        d = dict(row)
        d["config_json"] = json.loads(d["config_json"])
        print(json.dumps(d, indent=1))
    elif a.rcmd == "compare":
        ra, rb = registry.get(a.a), registry.get(a.b)
        if not ra or not rb:
            sys.exit("run id not found")
        fields = [
            "name",
            "universe",
            "timeframe",
            "exit_type",
            "costs_route",
            "slippage_bp",
            "trades",
            "net_bps",
            "pf",
            "tstat",
            "total_net",
            "max_dd",
            "win_rate",
            "oos_net_bps",
            "validated",
            "run_dir",
        ]
        _print_rows([[f, ra[f], rb[f]] for f in fields], ["field", f"run {a.a}", f"run {a.b}"])


if __name__ == "__main__":
    main()
