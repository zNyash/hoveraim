import json
from datetime import datetime, timezone

from hoveraim.recorder import PlayWriter, reduce_message

MSG = {
    "state": {"number": 2, "name": "play"},
    "game": {"focused": True, "paused": False},
    "beatmap": {"checksum": "a" * 32, "mode": {"number": 0, "name": "osu"},
                "time": {"live": 12345, "firstObject": 1000, "lastObject": 90000}},
    "play": {"failed": False, "playerName": "NYASH", "mode": {"number": 0, "name": "osu"},
             "mods": {"number": 64, "name": "DT", "rate": 1.5, "checksum": "x", "array": []}},
}


def test_reduce_message_keeps_what_sync_needs():
    r = reduce_message(MSG, wall=1700000000.25)
    assert r == {"t": 1700000000.25, "state": 2, "md5": "a" * 32, "live": 12345, "mods": 64, "rate": 1.5,
                 "failed": False, "paused": False, "mode": 0, "player": "NYASH"}


def test_reduce_message_tolerates_missing_fields():
    r = reduce_message({"state": {"number": 0}}, wall=1.0)
    assert r["state"] == 0 and r["md5"] == "" and r["rate"] == 1.0


def test_writer_logs_play_samples_and_state_changes_only(tmp_path):
    w = PlayWriter(tmp_path)
    menu = dict(reduce_message(MSG, 1.0), state=0)
    w.write(menu)            # first message: a state change → written
    w.write(dict(menu, t=1.1))  # still menu → skipped
    p1 = reduce_message(MSG, 2.0)
    w.write(p1)              # → play
    w.write(dict(p1, t=2.15, live=12500))
    w.close()
    files = list(tmp_path.glob("*.jsonl"))
    assert len(files) == 1
    day = datetime.fromtimestamp(1.0, timezone.utc).strftime("%Y-%m-%d")
    assert files[0].name == f"tosu-{day}.jsonl"
    lines = [json.loads(x) for x in files[0].read_text().splitlines()]
    assert [x["t"] for x in lines] == [1.0, 2.0, 2.15]


def test_record_against_fake_tosu(tmp_path):
    import asyncio

    import websockets

    from hoveraim.recorder import record

    async def main():
        async def handler(ws):
            for live in (0, 150, 300):
                await ws.send(json.dumps(dict(MSG, beatmap=dict(MSG["beatmap"], time={"live": live}))))
            await ws.send(json.dumps({"state": {"number": 7}}))
            await asyncio.sleep(0.2)

        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            task = asyncio.create_task(record(f"ws://127.0.0.1:{port}", tmp_path, retry_s=0.05))
            await asyncio.sleep(0.5)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    asyncio.run(main())
    lines = [json.loads(x) for f in tmp_path.glob("*.jsonl") for x in f.read_text().splitlines()]
    assert [x["live"] for x in lines if x["state"] == 2][:3] == [0, 150, 300]
    assert lines[3]["state"] == 7


def test_reduce_message_keeps_end_of_play_results():
    msg = dict(MSG, play=dict(MSG["play"], hits={"300": 120, "100": 7, "50": 1, "0": 3, "geki": 9, "katu": 2},
                              accuracy=95.123, unstableRate=88.5, combo={"current": 10, "max": 140}))
    r = reduce_message(msg, wall=1.0)
    assert r["hits"] == [120, 7, 1, 3]
    assert r["acc"] == 95.123
    assert r["ur"] == 88.5
    assert r["combo"] == 140


def test_reduce_message_without_results_has_no_result_keys():
    r = reduce_message(MSG, wall=1.0)
    assert not {"hits", "acc", "ur", "combo"} & set(r)
