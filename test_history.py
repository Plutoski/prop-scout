"""test_history.py - long history can start on any date. Run: python test_history.py"""
import pandas as pd
import history


def _record(monkey_urls):
    def fake(url, tries=7):
        monkey_urls.append(url)
        return None
    return fake


def test_frames_uses_start():
    urls = []
    real = history._get
    history._get = _record(urls)
    try:
        start, end = pd.Timestamp("2020-01-01", tz="UTC"), pd.Timestamp("2020-03-10", tz="UTC")
        history.frames("BTCUSD", start=start, end=end)
        assert any("BTCUSDT-15m-2020-01.zip" in u for u in urls), urls
        assert any("BTCUSDT-15m-2020-02.zip" in u for u in urls)
        assert any("2020-03" in u for u in urls)
        assert not any("2019" in u for u in urls), [u for u in urls if "2019" in u]
        urls.clear()
        history.frames("EURUSD", start=start, end=end)
        assert any(u.endswith("/2020/1.csv.gz") for u in urls), urls
        assert any(u.endswith("/2020/10.csv.gz") for u in urls)
    finally:
        history._get = real


if __name__ == "__main__":
    test_frames_uses_start(); print("PASS test_frames_uses_start")
    print("All history tests passed.")
