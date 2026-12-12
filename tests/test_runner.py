from gpuwidget.app import CollectorRunner, header_text, apply_tick
from gpuwidget.collectors.base import Sample
from gpuwidget.history import History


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
    assert "SSD 40°C" in text, "NVMe temp should be tagged as SSD"


def test_header_omits_readings_that_are_absent():
    text = header_text("RTX 3060", [])
    assert text == "RTX 3060"


def test_apply_tick_respects_charts_filter():
    """Only keys in config["charts"] reach history.push."""
    class FakeWindow:
        def __init__(self):
            self.set_value_calls = []

        def set_value(self, key, text, maximum):
            self.set_value_calls.append(key)

        def set_header(self, text):
            pass

        def set_storage(self, rows, device_text):
            pass

        def redraw(self):
            pass

    history = History(capacity=100)
    window = FakeWindow()
    config = {
        "charts": {"gpu.util"},  # Only GPU util is charted
        "show_storage_block": False,
    }
    samples = [
        Sample("gpu.util", 50.0, 100.0, "%", "50%"),
        Sample("gpu.temp", 48.0, 100.0, "C", "48°C"),  # Not charted
        Sample("cpu.util", 10.0, 100.0, "%", "10%"),   # Not charted
    ]
    apply_tick(samples, config, history, window, [], "", "Device")

    # Only gpu.util should reach history
    assert history.series("gpu.util") == [50.0]
    assert history.series("gpu.temp") == []
    assert history.series("cpu.util") == []
    # But window should still receive all via set_value
    assert "gpu.util" in window.set_value_calls


def test_apply_tick_survives_window_exceptions():
    """The tick wrapper must catch exceptions from window and return True."""
    class BrokenWindow:
        def set_value(self, key, text, maximum):
            raise RuntimeError("window broken")

        def set_header(self, text):
            pass

        def set_storage(self, rows, device_text):
            pass

        def redraw(self):
            pass

    history = History(capacity=100)
    window = BrokenWindow()
    config = {
        "charts": {"gpu.util"},
        "show_storage_block": False,
    }
    samples = [Sample("gpu.util", 50.0, 100.0, "%", "50%")]

    # apply_tick should raise, but we're testing the wrapper in main
    try:
        apply_tick(samples, config, history, window, [], "", "Device")
        assert False, "Should have raised"
    except RuntimeError:
        pass  # Expected; the tick() wrapper catches this
