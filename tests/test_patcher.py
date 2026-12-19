# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 gimgiwer

from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

PATCHER_PATH = Path(__file__).resolve().parent.parent / "codex-desktop-patcher"


def _load_patcher():
    loader = importlib.machinery.SourceFileLoader("codex_desktop_patcher", str(PATCHER_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    loader.exec_module(mod)
    return mod


def build_asar(files: dict[str, bytes], block_size: int = 4096) -> bytes:
    """Build a minimal valid Electron ASAR archive with SHA-256 integrity metadata."""
    tree: dict = {"files": {}}
    payloads: list[bytes] = []
    offset = 0

    for rel, content in files.items():
        parts = rel.split("/")
        node = tree["files"]
        for part in parts[:-1]:
            node = node.setdefault(part, {"files": {}})["files"]
        blocks = [
            hashlib.sha256(content[i : i + block_size]).hexdigest()
            for i in range(0, len(content), block_size)
        ] or [hashlib.sha256(b"").hexdigest()]
        node[parts[-1]] = {
            "size": len(content),
            "offset": str(offset),
            "integrity": {
                "algorithm": "SHA256",
                "hash": hashlib.sha256(content).hexdigest(),
                "blockSize": block_size,
                "blocks": blocks,
            },
        }
        payloads.append(content)
        offset += len(content)

    hdr_json = json.dumps(tree, separators=(",", ":")).encode("utf-8")
    pad = (4 - (len(hdr_json) % 4)) % 4
    padded_len = len(hdr_json) + pad
    obj_size = 4 + padded_len
    pickle_hdr_size = 4 + obj_size
    header = (
        struct.pack("<IIII", 4, pickle_hdr_size, obj_size, len(hdr_json))
        + hdr_json
        + (b"\x00" * pad)
    )
    return header + b"".join(payloads)


def _webview_fixtures(*, include_dictation: bool = True, fast_only: bool = False) -> dict[str, bytes]:
    ui_gate = b'function f(a){return"chatgpt"===a||"personalAccessToken"===a||"amazonBedrock"===a}'
    req_gate = b'if("chatgpt"!==b&&"personalAccessToken"!==b&&"amazonBedrock"!==b)return null;'
    q_def_unpatched = b'const isUsingCopilotInference=1;function g(c){return c.account?.type==="chatgpt"||c.account?.type==="amazonBedrock"}'
    q_exp_unpatched = b'const serviceTier="priority";function h(d){return d?.type==="chatgpt"||d?.type==="amazonBedrock"?1:0}'
    decoy_def = b'function decoyA(x){return x.account?.type==="chatgpt"||x.account?.type==="amazonBedrock"}'
    decoy_exp = b'function decoyB(y){return y?.type==="chatgpt"||y?.type==="amazonBedrock"?1:0}'

    if fast_only:
        ui_gate = b'function f(a){return!0/*cdfp:ui-access                                             */}'
        req_gate = b'if(!1/*cdfp:request-access                                         */)return null;'
        q_def_unpatched = b'const isUsingCopilotInference=1;function g(c){return!0/*cdfp:queue-default-access                                */}'
        q_exp_unpatched = b'const serviceTier="priority";function h(d){return!0/*cdfp:queue-explicit-access                          */?1:0}'

    # Include multi-block (>4096 bytes) file to verify multi-block SHA-256 recomputation.
    big_js = b"\n".join([ui_gate] * 6 + [b"/*pad*/" * 700] + [req_gate] * 7)
    files: dict[str, bytes] = {
        "assets/big.js": big_js,
        "assets/queue.js": q_def_unpatched + b"\n" + q_exp_unpatched,
        "assets/decoys.js": (b"/*" + b"x" * 400 + b"*/\n" + decoy_def + b"\n" + decoy_exp + b"\n/*" + b"y" * 400 + b"*/"),
    }
    if include_dictation:
        dict_gate = (
            b'let a=e(p.d,"4100906017"),b=e(p.J,"4100906017"),'
            b'{authLoading:c,authMethod:d}=e(l.P),f=c||a;'
            b'return{isLoading:f,isError:!1,isCapable:!f&&b&&"chatgpt"===d}'
        )
        tr_calls = [
            (
                b'fetch("/transcribe",{method:"POST",body:g,headers:{"Content-Type":`multipart/form-data; boundary=${u}`'
                b',...o.J()},signal:t.signal,expectedIdentity:t.expectedIdentity,retry:!1})'
            ),
            (
                b'fetch("/transcribe",{method:"POST",body:u,headers:{"Content-Type":`multipart/form-data; boundary=${l}`'
                b',...n.J()},signal:o.signal,expectedIdentity:o.expectedIdentity,retry:!1})'
            ),
            (
                b'fetch("/transcribe",{method:"POST",body:m,headers:{"Content-Type":`multipart/form-data; boundary=${d}`'
                b',...i.J()},signal:t.signal,expectedIdentity:t.expectedIdentity,retry:!1})'
            ),
        ]
        files["assets/dictation.js"] = b"\n".join([dict_gate, *tr_calls])
    return files


def _app_fixtures() -> dict[str, bytes]:
    q_def = b'const isUsingCopilotInference=1;function g(c){return c.account?.type==="chatgpt"||c.account?.type==="amazonBedrock"}'
    q_exp = b'const serviceTier="priority";function h(d){return d?.type==="chatgpt"||d?.type==="amazonBedrock"?1:0}'
    return {"main/index.js": q_def + b"\n" + q_exp}


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(PATCHER_PATH), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _write_resources(res_dir: Path, wv_files: dict[str, bytes], app_files: dict[str, bytes]) -> None:
    res_dir.mkdir(parents=True, exist_ok=True)
    (res_dir / "webview.asar").write_bytes(build_asar(wv_files))
    (res_dir / "app.asar").write_bytes(build_asar(app_files))


def test_check_apply_idempotent_and_restore_round_trip(tmp_path: Path) -> None:
    res_dir = tmp_path / "resources"
    bak_dir = tmp_path / "backups"
    _write_resources(res_dir, _webview_fixtures(), _app_fixtures())

    wv_orig = (res_dir / "webview.asar").read_bytes()
    app_orig = (res_dir / "app.asar").read_bytes()

    chk = _run_cli("check", "--resources-dir", str(res_dir))
    assert chk.returncode == 0, chk.stdout + chk.stderr
    assert "webview.asar: status=UNPATCHED integrity=OK" in chk.stdout
    assert "app.asar: status=UNPATCHED integrity=OK" in chk.stdout

    app_run = _run_cli("apply", "--resources-dir", str(res_dir), "--backup-dir", str(bak_dir))
    assert app_run.returncode == 0, app_run.stdout + app_run.stderr
    assert "webview.asar: status=PATCHED integrity=OK" in app_run.stdout
    assert "app.asar: status=PATCHED integrity=OK" in app_run.stdout

    wv_patched = (res_dir / "webview.asar").read_bytes()
    app_patched = (res_dir / "app.asar").read_bytes()
    assert len(wv_patched) == len(wv_orig)
    assert len(app_patched) == len(app_orig)
    assert b'function decoyA(x){return x.account?.type==="chatgpt"||x.account?.type==="amazonBedrock"}' in wv_patched
    assert b'function decoyB(y){return y?.type==="chatgpt"||y?.type==="amazonBedrock"?1:0}' in wv_patched
    assert wv_patched.count(b"http://127.0.0.1:2455/backend-api/transcribe") == 3
    assert (bak_dir / "webview.asar.latest").is_symlink()
    assert (bak_dir / "app.asar.latest").is_symlink()

    again = _run_cli("apply", "--resources-dir", str(res_dir), "--backup-dir", str(bak_dir))
    assert again.returncode == 0, again.stdout + again.stderr
    assert "Already patched (no changes needed)." in again.stdout

    rest = _run_cli("restore", "--resources-dir", str(res_dir), "--backup-dir", str(bak_dir))
    assert rest.returncode == 0, rest.stdout + rest.stderr
    assert hashlib.sha256((res_dir / "webview.asar").read_bytes()).digest() == hashlib.sha256(wv_orig).digest()
    assert hashlib.sha256((res_dir / "app.asar").read_bytes()).digest() == hashlib.sha256(app_orig).digest()


def test_transcribe_url_in_place_repatch(tmp_path: Path) -> None:
    res_dir = tmp_path / "resources"
    bak_dir = tmp_path / "backups"
    _write_resources(res_dir, _webview_fixtures(), _app_fixtures())

    first = _run_cli("apply", "--resources-dir", str(res_dir), "--backup-dir", str(bak_dir))
    assert first.returncode == 0, first.stdout + first.stderr
    sha_2455 = hashlib.sha256((res_dir / "webview.asar").read_bytes()).hexdigest()
    latest_target = os.readlink(bak_dir / "webview.asar.latest")

    second = _run_cli(
        "apply",
        "--resources-dir",
        str(res_dir),
        "--backup-dir",
        str(bak_dir),
        "--transcribe-url",
        "http://127.0.0.1:2456/backend-api/transcribe",
    )
    assert second.returncode == 0, second.stdout + second.stderr
    assert "status=NEEDS_URL_UPDATE integrity=OK" in second.stdout
    assert "webview.asar: status=PATCHED integrity=OK" in second.stdout
    data_2456 = (res_dir / "webview.asar").read_bytes()
    assert data_2456.count(b"http://127.0.0.1:2456/backend-api/transcribe") == 3
    assert data_2456.count(b"http://127.0.0.1:2455/backend-api/transcribe") == 0
    assert os.readlink(bak_dir / "webview.asar.latest") == latest_target

    third = _run_cli(
        "apply",
        "--resources-dir",
        str(res_dir),
        "--backup-dir",
        str(bak_dir),
        "--transcribe-url",
        "http://127.0.0.1:2455/backend-api/transcribe",
    )
    assert third.returncode == 0, third.stdout + third.stderr
    assert hashlib.sha256((res_dir / "webview.asar").read_bytes()).hexdigest() == sha_2455


def test_keep_backups_pruning(tmp_path: Path) -> None:
    res_dir = tmp_path / "resources"
    bak_dir = tmp_path / "backups"
    bak_dir.mkdir(parents=True)
    _write_resources(res_dir, _webview_fixtures(), _app_fixtures())

    old1 = bak_dir / "webview.asar.111111111111.orig"
    old2 = bak_dir / "webview.asar.222222222222.orig"
    old1.write_bytes(b"old1")
    old2.write_bytes(b"old2")
    os.utime(old1, (1000, 1000))
    os.utime(old2, (2000, 2000))

    run = _run_cli(
        "apply",
        "--resources-dir",
        str(res_dir),
        "--backup-dir",
        str(bak_dir),
        "--keep-backups",
        "1",
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert not old1.exists()
    assert not old2.exists()
    latest = bak_dir / "webview.asar.latest"
    assert latest.is_symlink()
    assert (bak_dir / os.readlink(latest)).is_file()


def test_partial_upgrade_preserves_existing_backup(tmp_path: Path) -> None:
    res_dir = tmp_path / "resources"
    bak_dir = tmp_path / "backups"
    bak_dir.mkdir(parents=True)
    _write_resources(res_dir, _webview_fixtures(fast_only=True), _app_fixtures())

    sentinel = bak_dir / "webview.asar.sentinel.orig"
    sentinel.write_bytes(b"pristine-sentinel")
    latest = bak_dir / "webview.asar.latest"
    latest.symlink_to(sentinel.name)

    run = _run_cli("apply", "--resources-dir", str(res_dir), "--backup-dir", str(bak_dir))
    assert run.returncode == 0, run.stdout + run.stderr
    assert "webview.asar: status=PARTIAL integrity=OK" in run.stdout
    assert "webview.asar: status=PATCHED integrity=OK" in run.stdout
    assert os.readlink(latest) == sentinel.name
    assert sentinel.read_bytes() == b"pristine-sentinel"


def test_refuses_unsupported_corrupt_and_invalid_url(tmp_path: Path) -> None:
    # Missing dictation fixtures -> UNSUPPORTED.
    res_bad = tmp_path / "unsupported"
    bak_dir = tmp_path / "backups"
    _write_resources(res_bad, _webview_fixtures(include_dictation=False), _app_fixtures())
    orig_bytes = (res_bad / "webview.asar").read_bytes()
    bad_run = _run_cli("apply", "--resources-dir", str(res_bad), "--backup-dir", str(bak_dir))
    assert bad_run.returncode != 0
    assert "UNSUPPORTED" in bad_run.stdout
    assert (res_bad / "webview.asar").read_bytes() == orig_bytes

    # Corrupted pre-patch SHA-256 hash -> integrity=FAIL.
    res_corrupt = tmp_path / "corrupt"
    _write_resources(res_corrupt, _webview_fixtures(), _app_fixtures())
    raw = bytearray((res_corrupt / "webview.asar").read_bytes())
    idx = raw.find(b'return"chatgpt"===a')
    assert idx != -1
    # Flip a byte inside a comment or harmless literal? Flip inside the patched file's payload.
    raw[idx - 1] = ord("X") if raw[idx - 1] != ord("X") else ord("Y")
    (res_corrupt / "webview.asar").write_bytes(bytes(raw))
    corrupt_run = _run_cli("apply", "--resources-dir", str(res_corrupt), "--backup-dir", str(bak_dir))
    assert corrupt_run.returncode != 0
    assert "integrity=FAIL" in corrupt_run.stdout

    # Invalid transcribe URL scheme.
    res_url = tmp_path / "badurl"
    _write_resources(res_url, _webview_fixtures(), _app_fixtures())
    url_run = _run_cli(
        "apply",
        "--resources-dir",
        str(res_url),
        "--backup-dir",
        str(bak_dir),
        "--transcribe-url",
        "file:///etc/passwd",
    )
    assert url_run.returncode != 0


def test_handles_duplicate_payloads_and_checks_all_entries(tmp_path: Path) -> None:
    res_dir = tmp_path / "resources"
    bak_dir = tmp_path / "backups"
    files = _webview_fixtures()
    files["assets/duplicate.js"] = files["assets/big.js"]
    files["assets/unrelated.js"] = b"integrity sentinel"
    files["assets/empty.js"] = b""
    _write_resources(res_dir, files, _app_fixtures())

    run = _run_cli("apply", "--resources-dir", str(res_dir), "--backup-dir", str(bak_dir))
    assert run.returncode == 0, run.stdout + run.stderr
    assert "webview.asar: status=PATCHED integrity=OK" in run.stdout

    # A file outside the patch set must still make the integrity check fail.
    webview = res_dir / "webview.asar"
    raw = bytearray(webview.read_bytes())
    marker = raw.find(b"unrelated.js")
    assert marker != -1
    payload_start = raw.find(b"integrity sentinel", marker)
    assert payload_start != -1
    raw[payload_start] ^= 1
    webview.write_bytes(raw)
    check = _run_cli("check", "--resources-dir", str(res_dir))
    assert check.returncode != 0
    assert "webview.asar: status=PATCHED_BAD_INTEGRITY integrity=FAIL" in check.stdout


def test_apply_rolls_back_first_archive_if_second_write_fails(tmp_path: Path, monkeypatch) -> None:
    mod = _load_patcher()
    res_dir = tmp_path / "resources"
    bak_dir = tmp_path / "backups"
    _write_resources(res_dir, _webview_fixtures(), _app_fixtures())
    original_webview = (res_dir / "webview.asar").read_bytes()
    original_atomic_write = mod.atomic_write_bytes

    def fail_on_app(dest: Path, content: bytes, mode: int) -> None:
        if dest.name == "app.asar":
            raise OSError("simulated second archive failure")
        original_atomic_write(dest, content, mode)

    monkeypatch.setattr(mod, "atomic_write_bytes", fail_on_app)
    args = type("Args", (), {
        "resources_dir": str(res_dir),
        "backup_dir": str(bak_dir),
        "transcribe_url": mod.DEFAULT_TRANSCRIBE_URL,
        "keep_backups": 1,
    })()
    try:
        mod.cmd_apply(args)
    except OSError as exc:
        assert "simulated" in str(exc)
    else:
        raise AssertionError("apply unexpectedly succeeded")
    assert (res_dir / "webview.asar").read_bytes() == original_webview


def test_default_backup_dir_uses_xdg_state_home_for_non_root(monkeypatch) -> None:
    if os.geteuid() == 0:
        return
    mod = _load_patcher()
    monkeypatch.setenv("XDG_STATE_HOME", "/tmp/custom-xdg-state")
    assert mod.default_backup_dir() == Path("/tmp/custom-xdg-state/codex-desktop-patcher/backups")


def test_is_codex_desktop_running_and_restart_notice(tmp_path: Path, monkeypatch, capsys) -> None:
    import argparse

    mod = _load_patcher()
    app_dir = tmp_path / "chatgpt"
    res_dir = app_dir / "resources"
    bak_dir = tmp_path / "backups"
    _write_resources(res_dir, _webview_fixtures(), _app_fixtures())

    proc_dir = tmp_path / "proc"
    (proc_dir / "100").mkdir(parents=True)
    (proc_dir / "100" / "exe").symlink_to("/usr/bin/bash")
    assert not mod.is_codex_desktop_running(res_dir, proc_root=proc_dir)

    (proc_dir / "200").mkdir()
    (proc_dir / "200" / "exe").symlink_to(app_dir / "ChatGPT")
    assert mod.is_codex_desktop_running(res_dir, proc_root=proc_dir)

    (proc_dir / "200" / "exe").unlink()
    (proc_dir / "200" / "exe").symlink_to(f"{app_dir / 'ChatGPT'} (deleted)")
    assert mod.is_codex_desktop_running(res_dir, proc_root=proc_dir)

    # Without a running process, apply prints no restart note.
    monkeypatch.setattr(mod, "is_codex_desktop_running", lambda _r: False)
    args = argparse.Namespace(
        resources_dir=str(res_dir),
        backup_dir=str(bak_dir),
        transcribe_url=mod.DEFAULT_TRANSCRIBE_URL,
        keep_backups=1,
    )
    assert mod.cmd_apply(args) == 0
    assert "restart it to load" not in capsys.readouterr().out

    # Restore and apply with a simulated running process -> prints restart note.
    monkeypatch.setattr(mod, "is_codex_desktop_running", lambda _r: True)
    assert mod.cmd_restore(args) == 0
    assert "Note: Codex Desktop is running; restart it to load the restored ASARs." in capsys.readouterr().out
    assert mod.cmd_apply(args) == 0
    assert "Note: Codex Desktop is running; restart it to load the patched ASARs." in capsys.readouterr().out


def test_version_flag() -> None:
    res = _run_cli("--version")
    assert res.returncode == 0
    assert res.stdout.strip() == "codex-desktop-patcher 2026.12.19.1"
