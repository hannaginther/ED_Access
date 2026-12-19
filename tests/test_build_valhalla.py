"""Offline checks of setup safeguards. No routing evidence or network calls."""
import json
import sys
from types import SimpleNamespace

import pytest

import build_valhalla as b


def test_missing_inputs_are_all_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "version", lambda name: "0")
    with pytest.raises(SystemExit) as exc:
        b.inputs(tmp_path)
    assert all(s in str(exc.value) for s in (*b.PBF, b.VERSION))


def test_reject_html_instead_of_extract(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "version", lambda name: b.VERSION)
    for name in b.PBF:
        (tmp_path / name).write_text("HTML error")
    with pytest.raises(SystemExit, match="Invalid OSM PBF"):
        b.inputs(tmp_path)


def test_header_alone_cannot_pass_as_dated_extract(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "version", lambda name: b.VERSION)
    for name in b.PBF:
        (tmp_path / name).write_bytes(b"OSMHeader")
    with pytest.raises(SystemExit, match="SHA-256"):
        b.inputs(tmp_path)


def test_build_verifies_before_reuse(tmp_path, monkeypatch):
    calls = []
    def fake_route(request):
        assert request["costing"] == "auto" and len(request["locations"]) == 2
        assert all(p["lon"] < 0 and p["lat"] > 0 for p in request["locations"])
        return {"trip": {"summary": {"time": 60, "length": 1}}}

    def fake_config(tile_dir, tile_extract):
        assert not tile_extract
        return {"mjolnir": {"tile_dir": tile_dir}}

    fake = SimpleNamespace(Actor=lambda path: SimpleNamespace(route=fake_route), get_config=fake_config)
    monkeypatch.setitem(sys.modules, "valhalla", fake)
    monkeypatch.setattr(b.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    # Only temporary files are used. No test result goes into the real map folder.
    marker = tmp_path / "verified.json"
    manifest = {"test": True}
    b.build(b.PBF, manifest, tmp_path)
    b.build(b.PBF, manifest, tmp_path)
    assert [cmd[3] for cmd in calls] == ["valhalla_build_admins", "valhalla_build_tiles"]
    assert all(cmd[-2:] == list(b.PBF) for cmd in calls)
    config = json.loads((tmp_path / json.loads(marker.read_text())["config"]).read_text())
    assert config["mjolnir"]["traffic_extract"] == ""
    assert json.loads(marker.read_text())["inputs"] == manifest
    with pytest.raises(SystemExit, match="differ"):
        b.build(b.PBF, {"test": False}, tmp_path)


@pytest.mark.parametrize("value", [float("nan"), 0, -1, float("inf")])
def test_unusable_times_cannot_pass(value):
    actor = SimpleNamespace(route=lambda request: {"trip": {"summary": {"time": value, "length": 1}}})
    with pytest.raises(ValueError, match="no usable"):
        b.one_trip(actor)


def test_cli_finds_unactivated_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin")
    calls = []
    monkeypatch.setattr(b.subprocess, "run", lambda cmd, **kw: calls.append(kw))
    b.run_builder("valhalla_build_tiles", tmp_path / "config.json", b.PBF)
    assert calls[0]["env"]["PATH"].split(b.os.pathsep)[0] == str(b.Path(sys.executable).parent)
    assert calls[0]["cwd"] == tmp_path and calls[0]["check"]
