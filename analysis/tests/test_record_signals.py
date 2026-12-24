"""record must work where some POSIX signals don't exist (Windows has no SIGHUP). Runs on every OS."""
import asyncio
import signal
import socket

from hoveraim.recorder import run_record


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _short(url, directory):
    await asyncio.sleep(0.2)


def test_record_without_sighup(tmp_path, monkeypatch):
    monkeypatch.delattr(signal, "SIGHUP", raising=False)  # as on Windows
    port = _free_port()
    srv = socket.socket()
    srv.bind(("127.0.0.1", port))
    srv.listen(1)
    try:
        before = signal.getsignal(signal.SIGTERM)
        rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", launch=False,
                        recorder=_short, log_path=tmp_path / "tosu.log")
    finally:
        srv.close()
    assert rc == 0
    assert signal.getsignal(signal.SIGTERM) == before  # handlers put back
