from gpuwidget.app import track_processes
from gpuwidget.chart import stack
from gpuwidget.collectors.base import Sample
from gpuwidget.processes import VramProcesses, label_for, read_label


def tracker(capacity=5):
    return VramProcesses(capacity, labeler=lambda pid: f"job{pid}")


def named(vram):
    return {layer.label: layer for layer in vram.layers()}


def test_label_uses_the_scripts_folder():
    cmd = ["/usr/bin/python", "-W", "ignore", "-u", "out/run_a/sample.py"]
    assert label_for(cmd, "/home/me/proj") == "run_a/sample.py"


def test_label_falls_back_to_the_working_directory():
    assert label_for(["python3", "train.py"], "/home/me/proj") == "proj/train.py"


def test_label_skips_folders_that_say_nothing():
    assert label_for(["python", "scripts/train.py"], "/home/me/proj") == "proj/train.py"


def test_label_adds_the_config_or_checkpoint():
    base = ["python", "train.py"]
    assert label_for(base + ["--config", "c/big.yaml"], "/x/proj") == "proj/train.py · big.yaml"
    assert label_for(base + ["--ckpt=runs/e99.pt"], "/x/proj") == "proj/train.py · e99.pt"
    assert label_for(base + ["c/small.yaml"], "/x/proj") == "proj/train.py · small.yaml"


def test_label_never_shows_other_arguments():
    label = label_for(["python", "train.py", "--api-key", "s3cret"], "/x/proj")
    assert label == "proj/train.py"


def test_label_handles_modules_and_other_programs():
    assert label_for(["python", "-m", "pkg.train"], "/x/proj") == "proj/pkg.train"
    assert label_for(["/usr/bin/ollama", "serve"], "/") == "ollama"


def test_an_unreadable_process_is_named_by_pid(tmp_path):
    assert read_label(42, proc=str(tmp_path)) == "PID 42"


def test_layers_add_up_to_the_total():
    vram = tracker()
    vram.push(10.0, {1: 6.0, 2: 3.0})
    assert [l.values[-1] for l in vram.layers()] == [6.0, 3.0, 1.0]
    assert stack(vram.layers())[-1][2] == [10.0]


def test_no_compute_process_means_no_layers():
    vram = tracker()
    vram.push(0.5, {})
    assert vram.layers() == []


def test_a_process_keeps_its_slot_when_a_bigger_one_starts():
    vram = tracker()
    vram.push(3.0, {1: 2.0})
    vram.push(9.0, {1: 2.0, 2: 6.0})
    assert named(vram)["job1"].slot == 0
    assert named(vram)["job2"].slot == 1
    assert named(vram)["job2"].values == [0.0, 6.0]


def test_an_ended_process_stays_until_it_scrolls_off():
    vram = tracker(capacity=2)
    vram.push(3.0, {1: 2.0})
    vram.push(1.0, {})
    assert named(vram)["job1"].alive is False
    vram.push(1.0, {})
    assert vram.layers() == []


def test_a_fourth_process_joins_other_unless_clearly_bigger():
    vram = tracker()
    vram.push(8.0, {1: 2.0, 2: 2.0, 3: 2.0, 4: 1.9})
    assert "job4" not in named(vram)
    vram.push(8.0, {1: 2.0, 2: 2.0, 3: 1.0, 4: 1.9})
    assert "job4" in named(vram) and "job3" not in named(vram)


def test_identical_names_get_the_pid():
    vram = VramProcesses(5, labeler=lambda pid: "proj/train.py")
    vram.push(8.0, {1: 2.0, 2: 2.0})
    assert [l.label for l in vram.layers()][:2] == ["proj/train.py · 1", "proj/train.py · 2"]


def test_a_failing_process_query_is_a_gap():
    class Gpu:
        def processes(self):
            raise RuntimeError("driver said no")

    vram = tracker()
    vram.push(3.0, {1: 2.0})
    track_processes([Sample("gpu.vram", 3.0, 12.0, "GiB", "")], Gpu(), vram)
    assert named(vram)["job1"].values == [2.0, None]
