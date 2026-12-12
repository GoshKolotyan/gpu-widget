from pathlib import Path

from gpuwidget.collectors.cpu import CpuCollector

FIXTURES = Path(__file__).parent / "fixtures"


def test_first_read_is_a_gap_because_there_is_no_previous_snapshot():
    c = CpuCollector(path=str(FIXTURES / "proc_stat_t0"))
    (sample,) = c.read()
    assert sample.key == "cpu.util"
    assert sample.value is None
    assert sample.text == "—"


def test_second_read_computes_utilization_from_the_delta():
    c = CpuCollector(path=str(FIXTURES / "proc_stat_t0"))
    c.read()
    c._path = str(FIXTURES / "proc_stat_t1")
    (sample,) = c.read()
    assert sample.value == 30.0
    assert sample.maximum == 100.0
    assert sample.unit == "%"
    assert sample.text == "30%"


def test_identical_snapshots_yield_a_gap_not_a_zero_division():
    c = CpuCollector(path=str(FIXTURES / "proc_stat_t0"))
    c.read()
    (sample,) = c.read()
    assert sample.value is None


def test_idle_counts_iowait_as_idle():
    # busy must exclude both idle and iowait; if iowait were counted as
    # busy, the t0 -> t1 delta above would read 100 * 300 / 1000 with a
    # different busy delta. This asserts the chosen convention directly.
    c = CpuCollector(path=str(FIXTURES / "proc_stat_t0"))
    assert c._snapshot() == (1500, 9600)


def test_describe():
    assert CpuCollector(path=str(FIXTURES / "proc_stat_t0")).describe() == "CPU"
