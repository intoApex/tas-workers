"""okx/metrics.py: the window returns and the current fall from the high (2026-12-09)."""
import importlib.util, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("okx_metrics", os.path.join(HERE, "..", "okx", "metrics.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
DAY = 86400000


def _rs(n, step=0.01):
    """n daily rows, each day +step, as (ts, pnl, ratio) with a cumulative ratio."""
    return [(i * DAY, 0.0, (1 + step) ** (i + 1) - 1) for i in range(n)]


def test_windows_need_enough_history():
    rs = _rs(200); eq = m.curve(rs, True)
    assert m.window_return(rs, eq, 30) is not None
    assert m.window_return(rs, eq, 180) is not None
    assert m.window_return(rs, eq, 360) is None  # 200 days can't show a 360-day return


def test_window_return_values():
    rs = _rs(400); eq = m.curve(rs, True)
    r = m.window_return(rs, eq, 360)
    # the base is the day before the cutoff, as for the 30- and 90-day windows
    assert abs(r - (1.01 ** 361 - 1)) < 1e-9


def test_drop_now():
    assert m.drop_now([1.0, 1.2, 0.9]) == 0.9 / 1.2 - 1
    assert m.drop_now([1.0, 1.1, 1.3]) == 0.0
    assert m.drop_now([]) is None


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"): v()
    print("ok")
