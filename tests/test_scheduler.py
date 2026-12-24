from datetime import datetime
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

import pytest

from subextractor.scheduler import next_run


def test_cron_next_run_with_timezone():
    now = datetime(2026, 12, 20, 19, 42, tzinfo=ZoneInfo("America/Sao_Paulo"))
    result = next_run("30 2 * * *", now)
    assert result == datetime(2026, 12, 21, 2, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))


def test_cron_every_six_hours():
    now = datetime(2026, 12, 20, 19, 42, tzinfo=ZoneInfo("UTC"))
    assert next_run("0 */6 * * *", now) == datetime(2026, 12, 21, 0, 0, tzinfo=ZoneInfo("UTC"))


def test_cron_rejects_invalid_expression():
    with pytest.raises(ValueError, match="Invalid CRON_SCHEDULE"):
        next_run("every six hours", datetime.now(ZoneInfo("UTC")))


def test_cron_weekday_names():
    now = datetime(2026, 12, 20, 19, 42, tzinfo=ZoneInfo("UTC"))
    assert next_run("0 4 * * sun", now) == datetime(2026, 12, 27, 4, 0, tzinfo=ZoneInfo("UTC"))


def test_step_field_and_dow_use_standard_cron_or_semantics():
    now = datetime(2026, 12, 20, 19, 42, tzinfo=ZoneInfo("UTC"))
    # When both day fields are restricted, traditional cron uses OR semantics.
    result = next_run("0 4 */2 * 0", now)
    assert result == datetime(2026, 12, 21, 4, 0, tzinfo=ZoneInfo("UTC"))


@pytest.mark.skipif(os.name != "posix", reason="POSIX signal test")
@pytest.mark.parametrize("stop", ["normal", "signal"])
def test_manual_and_scheduled_scans_skip_busy_lock(tmp_path, monkeypatch, caplog, stop):
    import logging
    import subextractor.cli as cli
    import subextractor.scheduler as scheduler
    from subextractor.models import RunSummary

    lock = tmp_path / "scan.lock"
    ready = tmp_path / "ready"
    release = tmp_path / "release"
    script = r'''
from pathlib import Path
import sys, time
import subextractor.cli as cli
from subextractor.models import RunSummary
cli.LOCK_PATH, ready, release = map(Path, sys.argv[1:])
cli.shutil.which = lambda binary: binary
def scan(args):
    ready.touch()
    while not release.exists():
        time.sleep(0.02)
    return RunSummary()
cli.run = scan
raise SystemExit(cli.main(["/media"]))
'''
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(lock), str(ready), str(release)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        deadline = time.monotonic() + 10
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists(), process.communicate(timeout=1) if process.poll() is not None else "scan did not start"
        monkeypatch.setattr(cli, "LOCK_PATH", lock)
        monkeypatch.setattr(cli, "_configure_logging", lambda level: None)
        monkeypatch.setattr(cli.shutil, "which", lambda binary: binary)
        scans = []
        monkeypatch.setattr(cli, "run", lambda args: scans.append(args) or RunSummary())
        monkeypatch.setattr(scheduler, "Path", lambda path: tmp_path)
        with caplog.at_level(logging.INFO):
            assert cli.main([str(tmp_path)]) == 0
            assert scheduler.execute_scan("scheduled run") == 0
        assert scans == []
        assert sum("another SubExtractor scan is already running" in record.message for record in caplog.records) == 2
        if stop == "normal":
            release.touch()
        else:
            process.send_signal(signal.SIGTERM)
        process.communicate(timeout=5)
        assert cli.main([str(tmp_path)]) == 0
        assert len(scans) == 1
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


@pytest.mark.skipif(os.name != "posix", reason="POSIX signal and process-group test")
@pytest.mark.parametrize("phase", ["extraction", "ocr", "copy"])
def test_sigterm_interrupts_scan_and_cleans_temporary_files(tmp_path, phase):
    media = tmp_path / "media"
    media.mkdir()
    temp = tmp_path / "container-tmp"
    temp.mkdir()
    video = media / "movie.mkv"
    video.write_bytes(b"video")
    destination = media / "movie.en.srt"
    destination.write_text("previous")
    ready = tmp_path / "ready"
    script = r'''
import os, subprocess, sys, time
from pathlib import Path
import subextractor.extract as extract
import subextractor.scheduler as scheduler
from subextractor.models import SubtitleTrack

phase, video, ready = sys.argv[1:]
video, ready = Path(video), Path(ready)
track = SubtitleTrack(0, "hdmv_pgs_subtitle" if phase == "ocr" else "subrip",
                      "eng", language="en", image_based=phase == "ocr", mkv_track_id=2)

def fake_mkv(video, track, output, tool):
    if phase == "extraction":
        subprocess.run([sys.executable, "-c",
                        "import pathlib,sys,time; pathlib.Path(sys.argv[1]).write_text('ready'); time.sleep(60)",
                        str(ready)], check=True)
    output.write_bytes(b"subtitle")

def fake_copy(source, output):
    output.write(b"partial")
    output.flush()
    ready.write_text("ready")
    time.sleep(60)

real_popen = subprocess.Popen
def fake_popen(command, **kwargs):
    if len(command) > 2 and command[2] == "subextractor.ocr_worker":
        worker = ("import pathlib,subprocess,sys,time; "
                  "child=subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                  "pathlib.Path(sys.argv[1]).write_text(str(child.pid)); time.sleep(60)")
        command = [sys.executable, "-c", worker, str(ready)]
    return real_popen(command, **kwargs)

extract._mkvextract_track = fake_mkv
if phase == "ocr":
    extract.subprocess.Popen = fake_popen
if phase == "copy":
    extract.shutil.copyfileobj = fake_copy
scheduler.execute_scan = lambda reason: extract.extract_track(video, track, overwrite=True)
raise SystemExit(scheduler.main())
'''
    env = os.environ.copy()
    env.update(TMPDIR=str(temp), RUN_ON_START="true", CRON_SCHEDULE="0 3 * * *", TZ="UTC")
    process = subprocess.Popen(
        [sys.executable, "-c", script, phase, str(video), str(ready)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        deadline = time.monotonic() + 10
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists(), process.communicate(timeout=1) if process.poll() is not None else "scan did not start"
        child_pid = int(ready.read_text()) if phase == "ocr" else None
        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=8)
        assert process.returncode == 0, (stdout, stderr)
        assert destination.read_text() == "previous"
        assert not list(media.glob(".subextractor-*"))
        assert not list(temp.iterdir())
        if child_pid is not None:
            status = Path(f"/proc/{child_pid}/stat")
            assert not status.exists() or status.read_text().split()[2] == "Z"
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
