"""A starting Frigate config for Reolink cameras, from names and IPs: ``python -m basil frigate-config``.

Layout per docs.frigate.video (camera_specific "Reolink", object_detectors), read Dec 10, 2026: http-flv into go2rtc,
record the main stream, detect on the sub stream. The login is never written; Frigate fills the {FRIGATE_*}
placeholders from its own environment.
"""
from __future__ import annotations

import ipaddress
import re
from typing import Any, Iterable

import yaml

NAME = re.compile(r"[a-z0-9_]+")
LOGIN = "&user={FRIGATE_RTSP_USER}&password={FRIGATE_RTSP_PASSWORD}"
HEADER = """\
# Frigate draft for Reolink cameras, written by: python -m basil frigate-config
# Before using it:
#  - turn HTTP on in each camera (advanced network settings)
#  - give Frigate FRIGATE_RTSP_USER and FRIGATE_RTSP_PASSWORD in its environment; don't type them in here
#  - 6 MP and larger cameras may need their RTSP address instead of the http-flv one
"""
OPENVINO_NOTE = "# OpenVINO needs /config/model_cache/yolo.onnx, exported at 320: see Frigate's object detector docs.\n"


def parse_camera(spec: str) -> tuple[str, str]:
    """'driveway=192.168.1.20' -> ('driveway', '192.168.1.20'). Raises ValueError on anything else."""
    name, _, ip = spec.partition("=")
    if not NAME.fullmatch(name):
        raise ValueError(f"camera name {name!r}: use lower-case letters, numbers and _")
    try:
        return name, str(ipaddress.IPv4Address(ip))
    except ValueError:  # the input isn't echoed: someone may have typed a login into it
        raise ValueError(f"camera {name}: give just its IP address, like {name}=192.168.1.20") from None


def build(cameras: Iterable[tuple[str, str]], openvino: bool = False) -> str:
    streams: dict[str, list[str]] = {}
    cams: dict[str, Any] = {}
    for name, ip in cameras:
        if name in cams:
            raise ValueError(f"two cameras are called {name}")
        base = f"ffmpeg:http://{ip}/flv?port=1935&app=bcs&stream=channel0_"
        streams[name] = [f"{base}main.bcs{LOGIN}#video=copy#audio=copy#audio=opus"]
        streams[f"{name}_sub"] = [f"{base}ext.bcs{LOGIN}"]
        cams[name] = {
            "ffmpeg": {"inputs": [
                {"path": f"rtsp://127.0.0.1:8554/{name}", "input_args": "preset-rtsp-restream", "roles": ["record"]},
                {"path": f"rtsp://127.0.0.1:8554/{name}_sub", "input_args": "preset-rtsp-restream",
                 "roles": ["detect"]},
            ]},
            "detect": {"enabled": True, "fps": 5},
        }
    if not cams:
        raise ValueError("name at least one camera")
    config: dict[str, Any] = {"mqtt": {"enabled": False}}  # turn on with a broker so Basil hears events
    if openvino:
        config["detectors"] = {"ov": {"type": "openvino", "device": "GPU"}}
        config["model"] = {"model_type": "yolo-generic", "width": 320, "height": 320, "input_tensor": "nchw",
                           "input_dtype": "float", "path": "/config/model_cache/yolo.onnx",
                           "labelmap_path": "/labelmap/coco-80.txt"}
    else:  # Frigate's built-in CPU model is 320x320
        config["detectors"] = {"cpu1": {"type": "cpu", "num_threads": 3}}
    config["go2rtc"] = {"streams": streams}
    config["cameras"] = cams
    return HEADER + (OPENVINO_NOTE if openvino else "") + yaml.safe_dump(config, sort_keys=False, width=1000)
