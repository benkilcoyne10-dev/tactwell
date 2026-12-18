"""Tests for basil.brain.hwtier, from Claude Duet package D14-2 (its read-only and CLI tests replaced: detect() runs
two read-only queries, and the CLI prints JSON for the installer)."""
import io, contextlib, json, os, unittest
from unittest import mock
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "local_models")
from basil.brain import hwtier as T

with open(os.path.join(HERE, "tier_cases.json")) as _f:
    CASES = json.load(_f)


class Cases(unittest.TestCase):
    def test_twenty_cases(self):
        self.assertEqual(len(CASES), 20)
        for c in CASES:
            r = T.classify(c["system"], c["video"], c["nvidia"])
            self.assertEqual(r["tier"], c["tier"], c["id"])
            self.assertTrue(r["reason"], c["id"])

    def test_each_tier_appears(self):
        self.assertEqual(sorted({c["tier"] for c in CASES}), [1, 2, 3, 4])

    def by(self, i):
        c = next(c for c in CASES if c["id"] == i)
        return T.classify(c["system"], c["video"], c["nvidia"])

    def test_windows_4gb_cap_is_not_trusted(self):
        r = self.by("16gb-rtx3070-no-smi")
        self.assertEqual(r["tier"], 2)
        self.assertIn("cap", r["notes"][0])
        self.assertEqual(self.by("16gb-rtx3060-12gb")["vram_gb"], 12.0)

    def test_two_gpus_picks_bigger(self):
        r = self.by("two-gpus")
        self.assertEqual(r["gpu"], "NVIDIA GeForce RTX 3080")
        self.assertTrue(any("2 graphics cards" in n for n in r["notes"]))

    def test_integrated_graphics_ignored(self):
        for i in ("8gb-intel-uhd", "16gb-iris", "16gb-radeon-780m", "64gb-cpu-only"):
            self.assertIsNone(self.by(i)["vram_gb"], i)

    def test_unified_needs_64gb(self):
        self.assertEqual(self.by("128gb-strix-halo")["tier"], 4)
        self.assertEqual(self.by("32gb-strix-halo-small")["tier"], 2)

    def test_low_ram_caps_tier(self):
        r = self.by("8gb-rtx3060-12gb")
        self.assertEqual(r["tier"], 1)
        self.assertIn("RAM under 16 GB", r["notes"][0])
        self.assertIn("below the minimum", self.by("6gb-old-laptop")["notes"][0])


class Parsing(unittest.TestCase):
    def test_wrapped_and_bom_and_crlf(self):
        s = "﻿\r\nTotalPhysicalMemory : 17179869184\r\n"
        v = "Name       : NVIDIA GeForce RTX 3060\r\n             Laptop GPU\r\nAdapterRAM : 4293918720\r\n"
        r = T.classify(s, v, "NVIDIA GeForce RTX 3060 Laptop GPU, 6144 MiB")
        self.assertEqual(r["gpu"], "NVIDIA GeForce RTX 3060 Laptop GPU")
        self.assertEqual(r["tier"], 2)

    def test_missing_or_bad_ram(self):
        for s in ("", "Name : x", "TotalPhysicalMemory : lots", "{not json"):
            with self.assertRaises(T.TierError):
                T.classify(s, "")

    def test_nvidia_lines_tolerant(self):
        self.assertEqual(T.parse_nvidia("garbage\nNVIDIA RTX A2000, 12282 MiB\n\n")[0]["bytes"], 12282 * 1024 * 1024)
        self.assertEqual(T.parse_nvidia("NVIDIA-SMI has failed"), [])

    def test_nvidia_only_card_added(self):
        r = T.classify("TotalPhysicalMemory : 34359738368", "", "NVIDIA GeForce RTX 4070, 12282 MiB")
        self.assertEqual(r["tier"], 3)


class Live(unittest.TestCase):
    def test_core_ultra_graphics_is_integrated(self):
        # this PC: Core Ultra 7 255H, 32 GB; Windows reports its 4 GB cap for the integrated GPU
        video = json.dumps([{"Name": "Intel(R) Graphics", "AdapterRAM": 4293918720}])
        r = T.classify(json.dumps({"TotalPhysicalMemory": 33197715456}), video)
        self.assertEqual(r["tier"], 2)
        self.assertIsNone(r["gpu"])
        self.assertEqual(r["notes"], [])

    def test_detect_runs_only_read_queries(self):
        ran = []

        def fake(cmd):
            ran.append(" ".join(cmd))
            if "Win32_ComputerSystem" in ran[-1]:
                return json.dumps({"TotalPhysicalMemory": 17179869184})
            return json.dumps([{"Name": "Intel(R) UHD Graphics", "AdapterRAM": 1073741824}])

        with mock.patch.object(T, "_run", fake), mock.patch.object(T.shutil, "which", return_value=None), \
                mock.patch.object(T.sys, "platform", "win32"):  # the Windows path, on any test machine
            r = T.detect()
        self.assertEqual(r["tier"], 2)
        self.assertEqual(len(ran), 2)
        self.assertTrue(all("Get-CimInstance" in c and "Set-" not in c for c in ran))

    def test_detect_on_a_mac_runs_only_read_queries(self):
        ran = []

        def fake(cmd):
            ran.append(cmd)
            return {"hw.memsize": "17179869184", "machdep.cpu.brand_string": "Apple M2"}[cmd[-1]]

        with mock.patch.object(T, "_run", fake), mock.patch.object(T.sys, "platform", "darwin"):
            r = T.detect()
        self.assertEqual((r["tier"], r["ram_gb"]), (2, 16.0))
        self.assertEqual(ran, [["sysctl", "-n", "hw.memsize"], ["sysctl", "-n", "machdep.cpu.brand_string"]])
        self.assertTrue(all(c[:2] == ["sysctl", "-n"] and len(c) == 3 and "=" not in c[2] for c in ran))  # reads only

    def test_unreadable_pc_is_tier_1(self):
        with mock.patch.object(T, "_run", return_value=""), mock.patch.object(T.shutil, "which", return_value=None):
            self.assertEqual(T.detect()["tier"], 1)

    def test_cli_prints_json_with_the_offer(self):
        hw = {"tier": 2, "reason": "x", "ram_gb": 16, "gpu": None, "vram_gb": None, "notes": []}
        buf = io.StringIO()
        with mock.patch.object(T, "detect", return_value=hw), contextlib.redirect_stdout(buf):
            self.assertEqual(T.main(), 0)
        out = json.loads(buf.getvalue())
        self.assertEqual(out["recommend"]["model"], "qwen3:4b-instruct-2507-q4_K_M")


if __name__ == "__main__":
    unittest.main()


def test_a_mac_reads_its_memory_from_sysctl(monkeypatch):
    """The Mac test runners: no PowerShell, so RAM read as None and every Mac got tier 1 and the smallest model."""
    from basil.brain import hwtier

    def answers(chip, ram):
        return lambda cmd: {"hw.memsize": str(ram), "machdep.cpu.brand_string": chip}[cmd[-1]]

    gb = 1024 ** 3
    big = hwtier.classify(*hwtier.mac_queries(answers("Apple M4 Max", 64 * gb)))
    assert big["tier"] == 4 and big["ram_gb"] == 64.0 and big["gpu"] == "Apple M4 Max"
    small = hwtier.classify(*hwtier.mac_queries(answers("Apple M2", 16 * gb)))
    assert small["tier"] == 2 and small["ram_gb"] == 16.0 and small["vram_gb"] is None
    intel = hwtier.classify(*hwtier.mac_queries(answers("Intel(R) Core(TM) i7-9750H CPU @ 2.60GHz", 16 * gb)))
    assert intel["tier"] == 2 and intel["gpu"] is None
    monkeypatch.setattr(hwtier.sys, "platform", "darwin")
    monkeypatch.setattr(hwtier, "_run", answers("Apple M1", 8 * gb))
    assert hwtier.detect()["ram_gb"] == 8.0
    monkeypatch.setattr(hwtier, "_run", lambda cmd: "")  # sysctl unreadable: tier 1, said plainly
    assert hwtier.detect() == {**hwtier.detect(), "tier": 1, "ram_gb": None}
