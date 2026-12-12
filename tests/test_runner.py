from gpuwidget.app import CollectorRunner, header_text
from gpuwidget.collectors.base import Sample


class Fixed:
    def __init__(self, samples):
        self._samples = samples

    def read(self):
        return list(self._samples)

    def describe(self):
        return "fixed"


class FailsAfter:
    def __init__(self, samples, succeed_times=1):
        self._samples = samples
        self._left = succeed_times

    def read(self):
        if self._left <= 0:
            raise RuntimeError("device gone")
        self._left -= 1
        return list(self._samples)

    def describe(self):
        return "flaky"


class AlwaysFails:
    def read(self):
        raise RuntimeError("never worked")

    def describe(self):
        return "broken"


GPU = Sample("gpu.util", 50.0, 100.0, "%", "50%")
CPU = Sample("cpu.util", 10.0, 100.0, "%", "10%")


def test_poll_concatenates_samples_from_every_collector():
    runner = CollectorRunner([Fixed([GPU]), Fixed([CPU])])
    assert [s.key for s in runner.poll()] == ["gpu.util", "cpu.util"]


def test_a_failing_collector_yields_gaps_for_its_known_keys():
    runner = CollectorRunner([FailsAfter([GPU], succeed_times=1)])
    assert runner.poll()[0].value == 50.0
    gapped = runner.poll()
    assert [s.key for s in gapped] == ["gpu.util"]
    assert gapped[0].value is None
    assert gapped[0].text == "—"


def test_a_failing_collector_does_not_stop_the_others():
    runner = CollectorRunner(
        [FailsAfter([GPU], succeed_times=1), Fixed([CPU])]
    )
    runner.poll()
    samples = {s.key: s for s in runner.poll()}
    assert samples["gpu.util"].value is None
    assert samples["cpu.util"].value == 10.0, "healthy collector keeps working"


def test_a_collector_that_never_worked_contributes_nothing_but_does_not_raise():
    runner = CollectorRunner([AlwaysFails(), Fixed([CPU])])
    samples = runner.poll()
    assert [s.key for s in samples] == ["cpu.util"]


def test_a_recovered_collector_resumes_reporting_values():
    class Flaky:
        def __init__(self):
            self.calls = 0

        def read(self):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("transient")
            return [GPU]

        def describe(self):
            return "flaky"

    runner = CollectorRunner([Flaky()])
    assert runner.poll()[0].value == 50.0
    assert runner.poll()[0].value is None
    assert runner.poll()[0].value == 50.0, "must recover, not latch to gaps"


def test_header_combines_the_device_name_with_selected_readings():
    samples = [
        Sample("gpu.temp", 48.0, 100.0, "C", "48°C"),
        Sample("gpu.power", 15.6, 170.0, "W", "16W"),
        Sample("gpu.clock_sm", 1905.0, 1905.0, "MHz", "1.9GHz"),
        Sample("nvme.temp", 40.0, 100.0, "C", "40°C"),
    ]
    text = header_text("NVIDIA GeForce RTX 3060", samples)
    assert text.startswith("NVIDIA GeForce RTX 3060")
    assert "48°C" in text
    assert "16W" in text
    assert "1.9GHz" in text


def test_header_omits_readings_that_are_absent():
    text = header_text("RTX 3060", [])
    assert text == "RTX 3060"
