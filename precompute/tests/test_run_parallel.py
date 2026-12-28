"""run.py --all-assets --parallel: slot pool, GPU idle probe, aggregation, SIGTERM reaping.
Fake stage commands (a python sleeper), fake probe script, fixtures under tmp_path. No GPU."""
import json
import os
import signal
import subprocess
import sys
import textwrap
import time

import pytest

from precompute import run

REPO = run.REPO

FAKE = textwrap.dedent('''
    import json, os, sys, time
    import subprocess
    name, rec, sleep, rc = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
    t0 = time.time()
    with open(rec + ".pid." + name, "w") as f: f.write(str(os.getpid()))
    if len(sys.argv) > 5 and sys.argv[5] == "hold":   # leftover grandchild inheriting stdout
        gc = subprocess.Popen(["sleep", "20"])
        with open(rec + ".gc." + name, "w") as f: f.write(str(gc.pid))
    if not os.environ.get("QUIET_STAGE"):   # quiet: no pipe write -> an orphan can't self-heal via EPIPE
        print("hello", name, flush=True)
    time.sleep(sleep)
    with open(rec, "a") as f:
        f.write(json.dumps(dict(name=name, gpu=os.environ.get("CUDA_VISIBLE_DEVICES"),
                                order=os.environ.get("CUDA_DEVICE_ORDER"),
                                t0=t0, t1=time.time(), rc=rc)) + "\\n")
    sys.exit(rc)
''')

PROBE = textwrap.dedent('''
    import sys
    sys.stdout.write(open(sys.argv[0] + ".csv").read())
''')


@pytest.fixture
def env(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    for n in ("a", "b", "c"):
        (raw / n / "colmap/dense/sparse_txt").mkdir(parents=True)
    monkeypatch.setattr(run, "RAW", str(raw))
    fake = tmp_path / "fake_stage.py"
    fake.write_text(FAKE)
    rec = str(tmp_path / "rec.jsonl")
    probe = tmp_path / "probe.py"
    probe.write_text(PROBE)
    csv = tmp_path / "probe.py.csv"
    csv.write_text("0, 10, 0\n1, 10, 0\n")
    monkeypatch.setenv("RUN_GPU_PROBE", str(probe))
    monkeypatch.setattr(run, "PROBE_INTERVAL_S", 0.05)
    cfg = {"sleep": 1.0, "rc": {}, "sleeps": {}, "hold": set()}

    def fake_cmd(stage, name, gpu, extra, built_root, with_decompose=False):
        return [sys.executable, str(fake), name, rec, str(cfg["sleeps"].get(name, cfg["sleep"])),
                str(cfg["rc"].get(name, 0))] + (["hold"] if name in cfg["hold"] else [])
    monkeypatch.setattr(run, "_cmd", fake_cmd)

    class E:
        pass
    e = E()
    e.cfg, e.csv, e.tmp, e.rec, e.fake = cfg, csv, tmp_path, rec, fake

    def go(*argv):
        monkeypatch.setattr(sys, "argv", ["run.py", *argv])
        with pytest.raises(SystemExit) as ei:
            run.main()
        return ei.value.code

    def records():
        if not os.path.exists(rec):
            return {}
        rows = [json.loads(l) for l in open(rec)]
        return {r["name"]: r for r in rows}
    e.go, e.records = go, records
    return e


def test_concurrent_two_gpus(env):
    t = time.time()
    code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--neutral", "--out-root", str(env.tmp / "out"))
    wall = time.time() - t
    r = env.records()
    # only assets a,b,c exist; with 2 gpus a and b overlap
    assert code == 0
    assert r["a"]["t0"] < r["b"]["t1"] and r["b"]["t0"] < r["a"]["t1"]
    assert {r["a"]["gpu"], r["b"]["gpu"]} == {"0", "1"}
    assert wall < 3.8  # 3 assets / 2 slots = 2 rounds of ~1s (+startup), not 3 sequential


def test_two_assets_wall_under_1_8(env):
    import shutil
    shutil.rmtree(os.path.join(run.RAW, "c"))
    t = time.time()
    code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--out-root", str(env.tmp / "out"))
    assert code == 0
    assert time.time() - t < 1.8
    r = env.records()
    assert r["a"]["t0"] < r["b"]["t1"] and r["b"]["t0"] < r["a"]["t1"]


def test_third_starts_on_freed_gpu(env):
    env.cfg["sleep"] = 1.2
    env.cfg["sleeps"] = {"b": 0.3}   # b frees gpu 1 first
    code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--out-root", str(env.tmp / "out"))
    assert code == 0
    r = env.records()
    first_done = min(r["a"]["t1"], r["b"]["t1"])
    assert r["c"]["t0"] >= first_done - 0.05
    freed = r["a"]["gpu"] if r["a"]["t1"] <= r["b"]["t1"] else r["b"]["gpu"]
    assert r["c"]["gpu"] == freed


def test_busy_gpu_skipped(env, capsys):
    env.csv.write_text("0, 9000, 0\n1, 10, 0\n")
    env.cfg["sleep"] = 0.3
    code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--gpu-wait-s", "2", "--out-root", str(env.tmp / "out"))
    assert code == 0
    r = env.records()
    assert {x["gpu"] for x in r.values()} == {"1"}
    rs = sorted(r.values(), key=lambda x: x["t0"])
    for x, y in zip(rs, rs[1:]):  # sequential on the single idle gpu
        assert y["t0"] >= x["t1"] - 0.05


def test_all_busy_reports_failed(env, capsys):
    env.csv.write_text("0, 9000, 0\n1, 10, 95\n")
    t = time.time()
    code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--gpu-wait-s", "1", "--out-root", str(env.tmp / "out"))
    assert code == 1
    assert time.time() - t < 8
    assert env.records() == {}
    out = capsys.readouterr().out
    for n in "abc":
        assert f"[run] {n}: FAILED" in out
    assert "no idle GPU" in out
    # rate-limited: a 1 s all-busy spell logs each GPU once, not once per 0.05 s probe
    assert out.count("gpu 0 busy") == 1 and out.count("gpu 1 busy") == 1


def test_failing_asset_does_not_stop_others(env):
    env.cfg["sleep"] = 0.2
    env.cfg["rc"] = {"a": 3}
    code = env.go("--all-assets", "--parallel", "--gpus", "0", "--stages", "export",
                  "--out-root", str(env.tmp / "out"))
    assert code == 1
    r = env.records()
    assert set(r) == {"a", "b", "c"} and r["a"]["rc"] == 3


def test_output_prefixed(env, capsys):
    env.cfg["sleep"] = 0.1
    env.go("--all-assets", "--parallel", "--gpus", "0", "--stages", "export",
           "--out-root", str(env.tmp / "out"))
    out = capsys.readouterr().out
    assert "[a@gpu0] hello a" in out


def test_parallel_requires_all_assets(env, capsys):
    with pytest.raises(SystemExit) as ei:
        sys.argv = ["run.py", "--asset", "a", "--parallel"]
        run.main()
    assert ei.value.code == 2
    assert "--parallel requires --all-assets" in capsys.readouterr().err


def test_empty_gpus_still_rejected(env):
    code = env.go("--all-assets", "--parallel", "--gpus", "", "--stages", "export",
                  "--neutral", "--out-root", str(env.tmp / "out"))
    assert isinstance(code, str) and "--gpus must be a comma list" in code


def test_out_of_order_rejected_with_parallel(env):
    code = env.go("--all-assets", "--parallel", "--stages", "transmission,export")
    assert isinstance(code, str) and "out of order" in code


def test_lone_export_refusal_lists_all_before_running(env):
    out = env.tmp / "out"
    for n in "ab":
        (out / n).mkdir(parents=True)
        (out / n / "asset_env_sh.json").write_text("{}")
    code = env.go("--all-assets", "--parallel", "--stages", "export", "--out-root", str(out))
    assert isinstance(code, str) and "[a]" in code and "[b]" in code
    assert env.records() == {}


def _drv(env, sleep="30"):
    drv = env.tmp / "drv.py"
    drv.write_text(textwrap.dedent(f'''
        import sys
        sys.path.insert(0, {REPO!r})
        from precompute import run
        run.RAW = {run.RAW!r}
        run.PROBE_INTERVAL_S = 0.05
        def c(stage, name, gpu, extra, built_root, with_decompose=False):
            return [sys.executable, {str(env.fake)!r}, name, {env.rec!r}, {sleep!r}, "0"]
        run._cmd = c
        sys.argv = ["run.py", "--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                    "--out-root", {str(env.tmp / "out")!r}]
        run.main()
    '''))
    return drv


def _pids(env, names="ab"):
    out = []
    for n in names:
        f = f"{env.rec}.pid.{n}"
        if os.path.exists(f) and open(f).read():
            out.append(int(open(f).read()))
    return out


def _alive(pids):
    alive = []
    for pid in pids:
        try:
            os.kill(pid, 0)
            alive.append(pid)
        except ProcessLookupError:
            pass
    return alive


@pytest.mark.parametrize("sig,rc", [(signal.SIGTERM, 143), (signal.SIGINT, 130)])
def test_signal_kills_children_clean_exit(env, sig, rc):
    p = subprocess.Popen([sys.executable, str(_drv(env))], env=dict(os.environ),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    pids = []
    try:
        deadline = time.time() + 8
        while time.time() < deadline and len(pids) < 2:
            pids = _pids(env)
            time.sleep(0.05)
        assert len(pids) == 2
        p.send_signal(sig)
        out, err = p.communicate(timeout=10)
        time.sleep(0.2)
        alive = _alive(pids)
        assert alive == [], f"orphan children survived {sig.name}: {alive}"
        assert p.returncode == rc, (p.returncode, err)
        assert "Traceback" not in err and "interrupted" in err
        assert "[run] a: not completed" in out and "[run] c: not completed" in out
    finally:
        p.kill()
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait(timeout=10)
        for pid in _alive(pids):
            os.kill(pid, signal.SIGKILL)


def _fake_procs(env):
    """pids whose cmdline runs this test's fake stage (orphan detector)."""
    res = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if str(env.fake).encode() in open(f"/proc/{d}/cmdline", "rb").read():
                    res.append(int(d))
            except OSError:
                pass
    return res


def test_signal_between_popen_and_thread_start_kills_all_children(env, monkeypatch):
    """R4: a signal after Popen returned for the 2nd asset (proc registered, pump thread not yet
    started) must not KeyError in cleanup nor orphan any child incl. the just-forked one."""
    real = run.threading.Thread
    n = {"starts": 0}

    class T(real):
        def start(self):
            n["starts"] += 1
            if n["starts"] == 2:
                raise run._Terminated()
            super().start()
    monkeypatch.setattr(run.threading, "Thread", T)
    try:
        code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                      "--out-root", str(env.tmp / "out"))
        assert code == 143
        time.sleep(0.2)
        assert n["starts"] == 2
        assert _fake_procs(env) == [], "orphan fake stage left after cleanup"
    finally:
        for pid in _fake_procs(env):
            os.kill(pid, signal.SIGKILL)


def test_signal_before_popen_slot_without_proc(env, monkeypatch):
    """R4: slot registered but its stage never forked (exception while building the command)."""
    calls = {"n": 0}
    real_cmd = run._cmd

    def cmd(*a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise run._Terminated()
        return real_cmd(*a, **k)
    monkeypatch.setattr(run, "_cmd", cmd)
    try:
        code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                      "--out-root", str(env.tmp / "out"))
        assert code == 143
        time.sleep(0.2)
        assert _fake_procs(env) == []
    finally:
        for pid in _fake_procs(env):
            os.kill(pid, signal.SIGKILL)


def _fail_all(env, out_root_name="out", wait="1"):
    t = time.time()
    code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--gpu-wait-s", wait, "--out-root", str(env.tmp / out_root_name))
    assert time.time() - t < 8
    assert code == 1
    assert env.records() == {} and _fake_procs(env) == []


@pytest.mark.parametrize("csv", [
    "garbage\n",                    # malformed
    "0, 10, 0, 7\n1, 10, 0, 7\n",    # extra columns
    "",                              # empty output
    "0, [N/A], 0\n1, 10, 0\n",       # [N/A] field poisons the whole probe
    "x, 10, 0\n",                   # non-integer index
])
def test_bad_probe_output_fails_closed(env, csv, capsys):
    env.csv.write_text(csv)
    _fail_all(env)
    out = capsys.readouterr().out
    for n in "abc":
        assert f"[run] {n}: FAILED rc=-1" in out


def test_probe_exit_nonzero_fails_closed(env, capsys):
    (env.tmp / "probe.py").write_text("import sys\nsys.exit(1)\n")
    _fail_all(env)
    out = capsys.readouterr()
    assert "gpu probe failed" in out.err and out.err.count("gpu probe failed") == 1
    for n in "abc":
        assert f"[run] {n}: FAILED rc=-1" in out.out


def test_unknown_gpu_index_is_not_idle(env, capsys):
    """R2: --gpus 1 but the probe only lists GPU 0 -> GPU 1 is NOT idle (fail closed)."""
    env.csv.write_text("0, 10, 0\n")
    t = time.time()
    code = env.go("--all-assets", "--parallel", "--gpus", "1", "--stages", "export",
                  "--gpu-wait-s", "1", "--out-root", str(env.tmp / "out"))
    assert code == 1 and time.time() - t < 8
    assert env.records() == {}
    assert "[run] a: FAILED rc=-1" in capsys.readouterr().out


def test_gpu_turning_busy_midrun_is_not_reused(env, capsys):
    """R3: gpu0 runs asset a, then turns busy; later assets must never land on gpu0."""
    import threading
    env.csv.write_text("0, 10, 0\n1, 9000, 0\n")   # only gpu0 idle -> a goes to gpu0
    env.cfg["sleeps"] = {"a": 1.0, "b": 0.3, "c": 0.3}

    def flip():
        deadline = time.time() + 8
        while time.time() < deadline and not os.path.exists(f"{env.rec}.pid.a"):
            time.sleep(0.02)
        env.csv.write_text("0, 9000, 95\n1, 10, 0\n")   # gpu0 busy now, gpu1 idle
    th = threading.Thread(target=flip)
    th.start()
    code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--gpu-wait-s", "3", "--out-root", str(env.tmp / "out"))
    th.join()
    r = env.records()
    assert code == 0
    assert r["a"]["gpu"] == "0"
    assert r["b"]["gpu"] == "1" and r["c"]["gpu"] == "1"


def test_child_env_pins_pci_bus_order(env, monkeypatch):
    monkeypatch.delenv("CUDA_DEVICE_ORDER", raising=False)
    env.cfg["sleep"] = 0.1
    assert env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--out-root", str(env.tmp / "out")) == 0
    assert {x["order"] for x in env.records().values()} == {"PCI_BUS_ID"}


def test_leftover_grandchild_holding_pipe_does_not_block_next_asset(env, monkeypatch):
    monkeypatch.setattr(run, "PIPE_DRAIN_S", 0.5)
    env.cfg["sleep"] = 0.2
    env.cfg["hold"] = {"a"}
    t = time.time()
    try:
        code = env.go("--all-assets", "--parallel", "--gpus", "0", "--stages", "export",
                      "--out-root", str(env.tmp / "out"))
        wall = time.time() - t
        r = env.records()
        assert code == 0 and set(r) == {"a", "b", "c"}
        assert r["b"]["t0"] - r["a"]["t1"] < 3
        assert wall < 6           # the lingering `sleep 20` must not gate the run
    finally:
        gc = f"{env.rec}.gc.a"
        if os.path.exists(gc):
            try:
                os.kill(int(open(gc).read()), signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_sequential_default_unchanged(env, monkeypatch, capsys):
    """No --parallel: sequential order a,b,c on gpus rotating, old output format."""
    calls = []

    class D:
        returncode = 0

    def fake_run(cmd, env=None, cwd=None):
        calls.append(env["CUDA_VISIBLE_DEVICES"])
        return D()
    monkeypatch.setattr(run.subprocess, "run", fake_run)
    code = env.go("--all-assets", "--gpus", "0,1", "--stages", "export", "--neutral",
                  "--out-root", str(env.tmp / "out"))
    assert code == 0
    assert calls == ["0", "1", "0"]
    out = capsys.readouterr().out
    assert "=== [a] stage=export gpu=0 ===" in out
    assert "[a@gpu" not in out


# ---- R44-1: a signal landing between fork and slot["proc"] must not orphan the child ----

def _selfsig_popen(monkeypatch, env, sig, nth=2):
    """subprocess.Popen whose nth instance sends a REAL signal to this process right after the
    fork completed (super().__init__ returned) -> the window between Popen and slot["proc"]."""
    real = run.subprocess.Popen
    n = {"calls": 0}

    class P(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            if str(env.fake) in str(a[0] if a else k.get("args")):   # stage children only
                n["calls"] += 1
                if n["calls"] == nth:
                    os.kill(os.getpid(), sig)
    monkeypatch.setattr(run.subprocess, "Popen", P)
    return n


@pytest.mark.parametrize("sig,rc", [(signal.SIGTERM, 143), (signal.SIGINT, 130)])
def test_signal_inside_popen_window_leaves_no_orphan(env, monkeypatch, sig, rc):
    env.cfg["sleep"] = 30
    monkeypatch.setenv("QUIET_STAGE", "1")
    n = _selfsig_popen(monkeypatch, env, sig, nth=2)
    old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
    try:
        code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                      "--out-root", str(env.tmp / "out"))
        assert code == rc
        assert n["calls"] >= 1
        time.sleep(0.3)
        assert _fake_procs(env) == [], "orphaned stage child after a signal inside Popen"
        assert {s: signal.getsignal(s) for s in old} == old      # handlers restored
    finally:
        for pid in _fake_procs(env):
            os.kill(pid, signal.SIGKILL)


def test_signal_while_registering_proc_leaves_no_orphan(env, monkeypatch):
    """The slot store is `slot["proc"], slot["t"] = proc, time.time()`: a signal inside the
    time.time() call (evaluated before the store) must not orphan the child either."""
    env.cfg["sleep"] = 30
    monkeypatch.setenv("QUIET_STAGE", "1")

    class T:
        fired = False

        def __getattr__(self, k):
            return getattr(time, k)

        def time(self):
            if not T.fired:
                T.fired = True
                os.kill(os.getpid(), signal.SIGTERM)
            return time.time()
    monkeypatch.setattr(run, "time", T())
    try:
        code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                      "--out-root", str(env.tmp / "out"))
        assert code == 143 and T.fired
        time.sleep(0.3)
        assert _fake_procs(env) == []
    finally:
        for pid in _fake_procs(env):
            os.kill(pid, signal.SIGKILL)


def test_second_signal_during_cleanup_does_not_orphan(env):
    """A child ignoring SIGTERM is SIGKILLed after the grace; a 2nd SIGTERM/SIGINT during that
    grace must not abort the wait-then-SIGKILL loop."""
    ign = env.tmp / "ign_stage.py"
    ign.write_text(textwrap.dedent('''
        import os, signal, sys, time
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        open(sys.argv[1] + ".pid." + sys.argv[2], "w").write(str(os.getpid()))
        time.sleep(60)
    '''))
    drv = env.tmp / "drv_ign.py"
    drv.write_text(textwrap.dedent(f'''
        import sys
        sys.path.insert(0, {REPO!r})
        from precompute import run
        run.RAW = {run.RAW!r}
        run.PROBE_INTERVAL_S = 0.05
        run._cmd = lambda stage, name, gpu, extra, built_root, with_decompose=False: [
            sys.executable, {str(ign)!r}, {env.rec!r}, name]
        sys.argv = ["run.py", "--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                    "--out-root", {str(env.tmp / "out")!r}]
        run.main()
    '''))
    p = subprocess.Popen([sys.executable, str(drv)], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, start_new_session=True)
    pids = []
    try:
        deadline = time.time() + 8
        while time.time() < deadline and len(pids) < 2:
            pids = _pids(env)
            time.sleep(0.05)
        assert len(pids) == 2
        p.send_signal(signal.SIGINT)
        time.sleep(0.5)
        p.send_signal(signal.SIGINT)
        p.communicate(timeout=15)
        time.sleep(0.2)
        assert _alive(pids) == [], "children survived a double signal"
        assert p.returncode == 130
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        for pid in _alive(pids):
            os.kill(pid, signal.SIGKILL)


def test_ingest_refused_asset_makes_parallel_exit_nonzero(env, monkeypatch, capsys):
    """Parity with the sequential path: a skipped ingest-refused asset keeps the exit nonzero."""
    monkeypatch.setattr(run, "_ingest_refusal",
                        lambda n, st: "refusing: [a] marker" if n == "a" else None)
    code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--out-root", str(env.tmp / "out"))
    assert code == 1
    r = env.records()
    assert set(r) == {"b", "c"}
    assert "SKIPPING ingest-refused" in capsys.readouterr().err


# ---- T44b (R81 follow-ups) ----

def test_sequential_children_pin_pci_bus_order_even_if_inherited(env, monkeypatch):
    """MINOR-1: an inherited FASTEST_FIRST must not survive; nvidia-smi index N == CVD N."""
    monkeypatch.setenv("CUDA_DEVICE_ORDER", "FASTEST_FIRST")
    seen = []

    class D:
        returncode = 0

    def fake_run(cmd, env=None, cwd=None):
        seen.append(env["CUDA_DEVICE_ORDER"])
        return D()
    monkeypatch.setattr(run.subprocess, "run", fake_run)
    assert env.go("--all-assets", "--gpus", "0,1", "--stages", "export", "--neutral",
                  "--out-root", str(env.tmp / "out")) == 0
    assert seen == ["PCI_BUS_ID"] * 3
    seen.clear()
    assert env.go("--asset", "a", "--stages", "export", "--neutral",
                  "--out-root", str(env.tmp / "out")) == 0
    assert seen == ["PCI_BUS_ID"]


def test_parallel_children_override_inherited_device_order(env, monkeypatch):
    monkeypatch.setenv("CUDA_DEVICE_ORDER", "FASTEST_FIRST")
    env.cfg["sleep"] = 0.1
    assert env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--out-root", str(env.tmp / "out")) == 0
    assert {x["order"] for x in env.records().values()} == {"PCI_BUS_ID"}


SCN = textwrap.dedent('''
    import os, signal, subprocess, sys, time
    rec, stage, name, modes = sys.argv[1:5]
    mode = dict(kv.split("=") for kv in modes.split(","))[name]
    def w(suffix, v):
        open(f"{rec}.{suffix}.{name}.{stage}", "w").write(str(v))
    if mode == "ign":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if mode == "honour":
        def h(*a):
            w("term", 1)
            os._exit(0)
        signal.signal(signal.SIGTERM, h)
    dn = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if mode == "leave" and stage == "export":      # finished stage leaves a grandchild behind
        gc = subprocess.Popen(["sleep", "60"], **dn)
        w("gc", gc.pid)
        sys.exit(0)
    if mode == "gcign":                            # TERM-ignoring grandchild, leader dies on TERM
        gc = subprocess.Popen([sys.executable, "-c",
            "import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(60)"], **dn)
        w("gc", gc.pid)
    w("pid", os.getpid())
    time.sleep(60)
''')


def _scn(env, modes, stages, sig=signal.SIGTERM, files=("pid",), settle=0.6, gpus="0,1",
         timeout=20):
    """Run run.py --parallel in a subprocess over SCN fake stages, wait for `files` of every
    asset to exist, send `sig`, return (rc, seconds_to_exit, err, alive_pids, found)."""
    (env.tmp / "scn.py").write_text(SCN)
    drv = env.tmp / "drv_scn.py"
    drv.write_text(textwrap.dedent(f'''
        import sys
        sys.path.insert(0, {REPO!r})
        from precompute import run
        run.RAW = {run.RAW!r}
        run.PROBE_INTERVAL_S = 0.05
        run._cmd = lambda stage, name, gpu, extra, built_root, with_decompose=False: [
            sys.executable, {str(env.tmp / "scn.py")!r}, {env.rec!r}, stage, name, {modes!r}]
        sys.argv = ["run.py", "--all-assets", "--parallel", "--gpus", {gpus!r}, "--stages",
                    {stages!r}, "--out-root", {str(env.tmp / "out")!r}]
        run.main()
    '''))
    names = sorted(dict(kv.split("=") for kv in modes.split(",")))
    last = stages.split(",")[-1]
    p = subprocess.Popen([sys.executable, str(drv)], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, start_new_session=True)
    found = {}
    try:
        def gather():
            res = {}
            for n in names:
                for f in files:
                    st = last if f == "pid" else "export" if stages.startswith("export") and \
                        f == "gc" and "," in stages else last
                    path = f"{env.rec}.{f}.{n}.{st}"
                    if os.path.exists(path) and open(path).read():
                        res[(n, f)] = int(open(path).read())
            return res
        deadline = time.time() + 10
        while time.time() < deadline:
            found = gather()
            if len(found) == len(names) * len(files):
                break
            time.sleep(0.05)
        assert len(found) == len(names) * len(files), found
        time.sleep(settle)
        t = time.time()
        p.send_signal(sig)
        out, err = p.communicate(timeout=timeout)
        took = time.time() - t
        time.sleep(0.3)
        return p.returncode, took, err, _alive(list(found.values())), found
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        for pid in _alive(list(found.values())):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_signal_kills_leftover_grandchild_of_finished_stage(env):
    """MINOR-2a: stage 1 (export) exited rc 0 leaving a grandchild; the group of a FINISHED
    stage must still be killed on SIGTERM (stage 2 is running)."""
    import shutil
    shutil.rmtree(os.path.join(run.RAW, "c"))
    # files: pid of the running stage 2, gc of the finished stage 1 (named ...export)
    rc, took, err, alive, found = _scn(env, "a=leave,b=leave", "export,transmission",
                                       files=("pid", "gc"))
    gcs = [pid for (n, f), pid in found.items() if f == "gc"]
    assert len(gcs) == 2
    assert rc == 143, err
    assert [p for p in alive if p in gcs] == [], "grandchild of a finished stage survived SIGTERM"
    assert alive == []


def test_sigterm_ignoring_grandchild_of_live_stage_is_sigkilled(env):
    """MINOR-2b: leader dies on SIGTERM, a TERM-ignoring grandchild in the same group must be
    SIGKILLed after the grace (no orphan), per GROUP not per leader."""
    import shutil
    shutil.rmtree(os.path.join(run.RAW, "c"))
    rc, took, err, alive, found = _scn(env, "a=gcign,b=gcign", "export", files=("pid", "gc"))
    assert rc == 143, err
    assert alive == [], f"TERM-ignoring grandchild orphaned: {alive}"
    assert took < 9


def test_cleanup_sigterms_every_group_and_is_time_bounded(env):
    """MINOR-5 M12/M15: a TERM-ignoring child makes cleanup wait out the grace; the OTHER child
    must still have received SIGTERM (its handler marker) rather than being SIGKILLed later,
    and the exit is bounded."""
    import shutil
    shutil.rmtree(os.path.join(run.RAW, "c"))
    rc, took, err, alive, found = _scn(env, "a=ign,b=honour", "export")
    assert rc == 143, err
    assert os.path.exists(f"{env.rec}.term.b.export"), "2nd child never got SIGTERM"
    assert alive == [] and took < 9


def test_cleanup_exit_fast_when_children_honour_sigterm(env):
    import shutil
    shutil.rmtree(os.path.join(run.RAW, "c"))
    rc, took, err, alive, found = _scn(env, "a=honour,b=honour", "export")
    assert rc == 143 and alive == [] and took < 3, (rc, took, err)


def test_gpus_dup_runs_one_asset_at_a_time(env):
    """MINOR-5 M1: --gpus 0,0 is ONE slot: never two assets on a GPU at once."""
    env.cfg["sleep"] = 0.4
    assert env.go("--all-assets", "--parallel", "--gpus", "0,0", "--stages", "export",
                  "--out-root", str(env.tmp / "out")) == 0
    rs = sorted(env.records().values(), key=lambda x: x["t0"])
    assert len(rs) == 3 and {x["gpu"] for x in rs} == {"0"}
    for x, y in zip(rs, rs[1:]):
        assert y["t0"] >= x["t1"] - 0.02


def test_handlers_restored_to_baseline_after_normal_and_interrupted(env, monkeypatch):
    """MINOR-5 M5: compare with FIXED baselines (not a snapshot another test may have polluted)."""
    for s, h in ((signal.SIGTERM, signal.SIG_DFL), (signal.SIGINT, signal.default_int_handler)):
        old = signal.getsignal(s)
        signal.signal(s, h)
    try:
        env.cfg["sleep"] = 0.1
        assert env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                      "--out-root", str(env.tmp / "out")) == 0
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
        assert signal.getsignal(signal.SIGINT) == signal.default_int_handler
        env.cfg["sleep"] = 30
        monkeypatch.setenv("QUIET_STAGE", "1")
        _selfsig_popen(monkeypatch, env, signal.SIGTERM, nth=1)
        assert env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                      "--out-root", str(env.tmp / "out")) == 143
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
        assert signal.getsignal(signal.SIGINT) == signal.default_int_handler
    finally:
        for pid in _fake_procs(env):
            os.kill(pid, signal.SIGKILL)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.signal(signal.SIGINT, signal.default_int_handler)


def test_short_gpu_wait_does_not_fail_idle_gpus(env, monkeypatch):
    """MINOR-3: the stall clock starts only after a probe found every GPU busy. With idle GPUs and
    --gpu-wait-s 1 < probe interval, assets waiting for the next probe must still run."""
    monkeypatch.setattr(run, "PROBE_INTERVAL_S", 1.5)
    env.cfg["sleep"] = 0.2
    code = env.go("--all-assets", "--parallel", "--gpus", "0", "--stages", "export",
                  "--gpu-wait-s", "1", "--out-root", str(env.tmp / "out"))
    assert code == 0
    assert set(env.records()) == {"a", "b", "c"}


@pytest.mark.parametrize("flag", ["--gpu-wait-s", "--gpu-idle-mem-mb", "--gpu-idle-util"])
@pytest.mark.parametrize("val", ["nan", "inf", "-inf", "-1", "abc"])
def test_numeric_flags_reject_non_finite_and_negative(env, capsys, flag, val):
    with pytest.raises(SystemExit) as ei:
        sys.argv = ["run.py", "--all-assets", "--parallel", flag, val]
        run.main()
    assert ei.value.code == 2
    assert flag in capsys.readouterr().err


def test_gpu_wait_s_zero_rejected(env, capsys):
    with pytest.raises(SystemExit) as ei:
        sys.argv = ["run.py", "--all-assets", "--parallel", "--gpu-wait-s", "0"]
        run.main()
    assert ei.value.code == 2 and "--gpu-wait-s" in capsys.readouterr().err


def test_desktop_gpu_unusable_by_default_but_baseline_mode_works(env, capsys):
    """MINOR-6: a display GPU idles at ~3.8 GB. Default stays fail-closed; the opt-in
    --gpu-idle-baseline compares against memory sampled at start."""
    env.csv.write_text("0, 3800, 6\n")
    env.cfg["sleep"] = 0.1
    _args = ["--all-assets", "--parallel", "--gpus", "0", "--stages", "export",
             "--out-root", str(env.tmp / "out")]
    assert env.go(*_args, "--gpu-wait-s", "1") == 1
    assert env.records() == {}
    assert env.go(*_args, "--gpu-wait-s", "3", "--gpu-idle-baseline") == 0
    assert set(env.records()) == {"a", "b", "c"}


def test_baseline_mode_still_sees_new_load_and_fails_closed(env, capsys):
    import threading
    env.csv.write_text("0, 3800, 6\n")
    env.cfg["sleeps"] = {"a": 0.6}
    env.cfg["sleep"] = 0.1

    def flip():
        deadline = time.time() + 8
        while time.time() < deadline and not os.path.exists(f"{env.rec}.pid.a"):
            time.sleep(0.02)
        env.csv.write_text("0, 9800, 6\n")       # someone else grabbed 6 GB: busy vs baseline
    th = threading.Thread(target=flip)
    th.start()
    code = env.go("--all-assets", "--parallel", "--gpus", "0", "--stages", "export",
                  "--gpu-wait-s", "1.5", "--gpu-idle-baseline", "--out-root", str(env.tmp / "out"))
    th.join()
    assert code == 1 and set(env.records()) == {"a"}
    # no baseline (first probe garbage) -> nothing runs
    env.csv.write_text("garbage\n")
    assert env.go("--all-assets", "--parallel", "--gpus", "0", "--stages", "export",
                  "--gpu-wait-s", "1", "--gpu-idle-baseline", "--out-root",
                  str(env.tmp / "out2")) == 1


def test_baseline_mode_gpu_without_baseline_is_not_idle(env):
    """A GPU absent from the first good probe has no baseline -> never idle (fail closed),
    even when it shows up quiet in a later probe."""
    import threading
    env.csv.write_text("1, 3800, 0\n")
    env.cfg["sleep"] = 0.2

    def flip():
        time.sleep(0.4)
        env.csv.write_text("0, 10, 0\n1, 3800, 0\n")
    th = threading.Thread(target=flip)
    th.start()
    code = env.go("--all-assets", "--parallel", "--gpus", "0,1", "--stages", "export",
                  "--gpu-wait-s", "1", "--gpu-idle-baseline", "--out-root", str(env.tmp / "out"))
    th.join()
    assert code == 0
    assert {x["gpu"] for x in env.records().values()} == {"1"}
