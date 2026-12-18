"""The wheel download that build_release.py documents must fill the folder the build checks: the package list comes
from the app's pyproject.toml (the `requirements` subcommand), not from the shorter developer requirements.txt."""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _br():
    spec = importlib.util.spec_from_file_location("build_release", ROOT / "scripts" / "build_release.py")
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    return br


def test_the_documented_download_uses_the_list_the_build_checks():
    br = _br()
    doc = br.__doc__
    wheels = doc[doc.index("Wheels:"):]
    m = re.search(r"-r (\S+)", wheels)
    assert m, "the pip download line names no list"
    listed = m.group(1)
    assert listed != "requirements.txt"
    assert f"build_release.py requirements APP > {listed}" in wheels


def test_the_requirements_command_lists_every_package_the_build_needs(capsys):
    br = _br()
    assert br.main(["requirements", str(ROOT)]) == 0
    printed = {br.parse_req(line)[0] for line in capsys.readouterr().out.splitlines() if line.strip()}
    wanted = {br.parse_req(r)[0] for r in br.core_requirements(str(ROOT))}
    assert wanted and printed == wanted
