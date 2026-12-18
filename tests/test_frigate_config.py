"""The Frigate draft parses, wires each camera's two streams, and never holds a login."""
import pytest
import yaml

from basil import frigateconfig
from basil.__main__ import build_parser


def test_two_cameras():
    text = frigateconfig.build([("driveway", "192.168.1.20"), ("gym", "192.168.1.21")])
    c = yaml.safe_load(text)
    assert set(c["cameras"]) == {"driveway", "gym"}
    assert set(c["go2rtc"]["streams"]) == {"driveway", "driveway_sub", "gym", "gym_sub"}
    record, detect = c["cameras"]["gym"]["ffmpeg"]["inputs"]
    assert (record["roles"], detect["roles"]) == (["record"], ["detect"])
    assert detect["path"].endswith("/gym_sub")
    assert "channel0_main" in c["go2rtc"]["streams"]["gym"][0]
    assert "channel0_ext" in c["go2rtc"]["streams"]["gym_sub"][0]
    assert c["cameras"]["gym"]["detect"]["fps"] == 5
    assert c["detectors"]["cpu1"]["type"] == "cpu"
    for urls in c["go2rtc"]["streams"].values():
        assert "user={FRIGATE_RTSP_USER}&password={FRIGATE_RTSP_PASSWORD}" in urls[0]


def test_openvino_when_asked():
    c = yaml.safe_load(frigateconfig.build([("gym", "10.0.0.5")], openvino=True))
    assert c["detectors"]["ov"]["type"] == "openvino"
    assert (c["model"]["width"], c["model"]["height"]) == (320, 320)


@pytest.mark.parametrize("bad", ["gym", "Gym=10.0.0.5", "gym=admin:hunter2@10.0.0.5", "gym=10.0.0.5/x", "a b=10.0.0.5"])
def test_bad_input_is_refused_without_echoing_a_login(bad):
    with pytest.raises(ValueError) as e:
        frigateconfig.parse_camera(bad)
    assert "hunter2" not in str(e.value)


def test_same_name_twice_and_no_cameras_are_refused():
    with pytest.raises(ValueError):
        frigateconfig.build([("gym", "10.0.0.5"), ("gym", "10.0.0.6")])
    with pytest.raises(ValueError):
        frigateconfig.build([])


def test_the_command_writes_the_file(tmp_path):
    out = tmp_path / "frigate.example.yml"
    args = build_parser().parse_args(["frigate-config", "gym=10.0.0.5", "--out", str(out)])
    assert args.func(None, args) == 0
    assert "gym" in yaml.safe_load(out.read_text(encoding="utf-8"))["cameras"]
