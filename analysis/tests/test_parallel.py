import os

import pytest

from hoveraim.parallel import LOW_PRIORITY, pmap, threads_from

posix_only = pytest.mark.skipif(os.name != "posix", reason="Linux process behaviour (fork, nice, shell-script fakes)")


@pytest.mark.parametrize("spec, cpus, want", [
    ("full", 8, 8), ("half", 8, 4), ("quarter", 8, 2), ("HALF", 8, 4), (None, 8, 4),
    ("quarter", 2, 1), ("half", 1, 1), ("full", 1, 1), ("3", 8, 3), (12, 8, 8), ("9", 8, 8), ("1", 8, 1),
])
def test_threads_from(spec, cpus, want):
    assert threads_from(spec, cpus) == want


@pytest.mark.parametrize("bad", ["0", "-2", "lots", "", 0])
def test_threads_from_rejects(bad):
    with pytest.raises(ValueError):
        threads_from(bad, 8)


def test_threads_from_uses_cpu_count():
    assert threads_from("full") == max(1, os.cpu_count() or 1)


def _square(x):
    return x * x


def _nice(_):
    return os.getpriority(os.PRIO_PROCESS, 0)


def test_pmap_keeps_order():
    assert pmap(_square, range(20), 3) == [x * x for x in range(20)]
    assert pmap(_square, [], 3) == []


@posix_only
def test_pmap_workers_run_at_low_priority():
    before = os.getpriority(os.PRIO_PROCESS, 0)
    assert all(n >= LOW_PRIORITY for n in pmap(_nice, range(4), 2))
    assert os.getpriority(os.PRIO_PROCESS, 0) == before  # the main process is left alone


def test_pmap_with_one_thread_runs_here():
    me = os.getpid()
    assert pmap(_pid, range(3), 1) == [me] * 3


def _pid(_):
    return os.getpid()


def test_threads_over_the_cpu_count_are_capped_and_say_so(capsys):
    import hoveraim.cli as cli
    n = os.cpu_count() or 1
    t = cli._threads(str(n + 5))
    assert t == n and "capped" in t.note and str(n) in t.note
    assert cli._threads("half").note == ""
