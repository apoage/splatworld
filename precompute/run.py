"""run.py — precompute driver.

Runs pipeline stages for an asset by convention, dispatching to a GPU via
CUDA_VISIBLE_DEVICES (CLAUDE.md: never multi-GPU a single job).

Path convention:
  raw model:  assets/raw/<name>/colmap/dense/{sparse_txt,images}   (from ingest)
  built:      assets/built/<name>/{train_base.ply, asset.vply, metrics_*.json}

Extensions: train_base.ply is genuine standard 3DGS (full SH, vanilla-loadable) and
KEEPS `.ply`. The non-vanilla extended outputs (asset + the decompose intermediate)
carry our schema, so they wear `.vply` (schema.ASSET_EXT) — the "use our reader" marker.
This is a filename/routing change only; the on-disk bytes + `splat_relight_schema` header
comment are unchanged (no SCHEMA_VERSION bump).

--asset accepts a bare name OR an `assets/raw/<name>` path (prefix stripped); the raw workspace dir
must exist or the run fails fast. Unknown CLI flags are a hard error (a typo must not become a different experiment).

--all-assets: SEQUENTIAL rotation by default (asset i on gpus[i % len(gpus)], one at a time).
--all-assets --parallel: one slot per GPU in --gpus, one asset per slot (CUDA_VISIBLE_DEVICES=<gpu>,
CUDA_DEVICE_ORDER=PCI_BUS_ID, own process group); the GPU is probed (nvidia-smi, or env RUN_GPU_PROBE=
<script>) before EVERY assignment; busy/unknown/unprobeable = not idle (fail closed: memory.used >
--gpu-idle-mem-mb or util > --gpu-idle-util). No idle GPU for --gpu-wait-s => rest FAIL (rc -1). One
asset failing doesn't stop others; exit 1 if any failed; child output prefixed `[<asset>@gpu<k>]`;
SIGTERM/Ctrl-C kills all child process groups, prints the ledger, exits 143/130.

Examples:
  python precompute/run.py --asset pxl_144634 --stages train_base,decompose,export --gpu 0
  python precompute/run.py --all-assets --parallel --gpus 0,1,2,3  # one asset per GPU, concurrently

Note: gsplat JIT needs CUDA_HOME + TORCH_CUDA_ARCH_LIST (see docs/decisions.md); run.py sets defaults if unset.
"""
from __future__ import annotations

import argparse, collections, json, math, os, signal, subprocess, sys, threading, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(REPO, "assets", "raw")
BUILT = os.path.join(REPO, "assets", "built")

# Stages implemented so far. bake_basis is M2+ TODO. `label` runs AFTER decompose and
# BEFORE export: it rewrites the per-Gaussian `label` column on decompose.vply so export
# preserves a real material mix instead of blanketing --label. transmission runs AFTER
# export (it rewrites the built asset.vply's per-Gaussian `trans`; scalar, no coord conv).
STAGE_ORDER = ["ingest", "train_base", "decompose", "label", "export", "transmission"]


def _normalize_asset(name: str) -> str:
    """Accept a bare asset name or an `assets/raw/<name>` path; return the bare name.
    Strips a leading assets/raw/ (any separator) and trailing slashes."""
    n = name.strip().replace("\\", "/").rstrip("/")
    prefix = "assets/raw/"
    idx = n.find(prefix)
    if idx != -1:
        n = n[idx + len(prefix):]
    n = n.rstrip("/")
    # A5-13: after the accepted `assets/raw/` spelling is stripped, only a BARE name may remain;
    # os.path.join(root, "/abs") == "/abs" and ".." would escape RAW and --out-root.
    if n in ("", ".", "..") or "/" in n or "\0" in n:
        sys.exit(f"--asset must be a bare asset name (or assets/raw/<name>), got {name!r}")
    return n


def _with_decompose(stages):
    """True when export is driven from decompose.vply in this run (decompose or label
    in-run; see run_asset)."""
    return ("decompose" in stages) or ("label" in stages)


def _export_overwrite_refusal(name, stages, built_root):
    """A1-01/T27: message if running `stages` would make `export` overwrite a decompose-built
    (relightable) asset with the M1 neutral placeholder, else None.

    Refuse iff (a) asset_env_sh.json exists next to the asset (export writes it ONLY in
    decompose mode and deletes it on every neutral export = exact marker), or (b)
    metrics_export.json says decompose_mode: true AND asset.vply exists, or (c) metrics
    is unreadable/corrupt/not a dict AND asset.vply exists (fail CLOSED: cannot prove the
    asset is neutral). Fresh asset dir (no asset.vply, no sidecar) is unaffected; a fresh
    clone IS refused for the hero names (asset_env_sh.json is tracked = marker (a))."""
    if "export" not in stages or _with_decompose(stages):
        return None
    d = os.path.join(built_root, name)
    mpath = os.path.join(d, "metrics_export.json")
    has_asset = os.path.exists(os.path.join(d, "asset.vply"))
    has_marker = os.path.exists(os.path.join(d, "asset_env_sh.json"))
    reason = None
    try:
        with open(mpath) as f:
            m = json.load(f)
        if not isinstance(m, dict):
            raise ValueError("not a dict")
        if m.get("decompose_mode") is True and has_asset:
            reason = f"{mpath} says decompose_mode: true"
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        if has_asset:
            reason = f"{mpath} is unreadable/corrupt, so it cannot be shown to be neutral"
    if has_marker and reason is None:
        reason = "asset_env_sh.json exists (written only by decompose-mode export)"
    if reason is None:
        return None
    what = ("built asset is decompose-built (relightable)" if has_asset else
            "built dir holds decompose-export leftovers (asset.vply is absent)")
    return (f"refusing: [{name}] {what}; {reason}; `export` without decompose/label in this "
            f"run would overwrite it with the M1 neutral placeholder and delete "
            f"asset_env_sh.json. Remedy: include decompose or label in --stages (e.g. "
            f"--stages label,export), or pass --neutral to deliberately overwrite.")


def _cmd(stage, name, gpu, extra, built_root, with_decompose=False):
    raw = os.path.join(RAW, name)
    built = os.path.join(built_root, name)
    if stage == "ingest":
        return [sys.executable, "-m", "precompute.stages.ingest",
                "--asset", name, "--gpu", "0", *extra]  # video discovered by token
    if stage == "train_base":
        return [sys.executable, "-m", "precompute.stages.train_base",
                "--sparse", os.path.join(raw, "colmap/dense/sparse_txt"),
                "--images", os.path.join(raw, "colmap/dense/images"),
                "--out", os.path.join(built, "train_base.ply"),
                "--gpu", "0", *extra]          # CUDA_VISIBLE_DEVICES already pins the GPU
    if stage == "decompose":
        return [sys.executable, "-m", "precompute.stages.decompose",
                "--in", os.path.join(built, "train_base.ply"),
                "--sparse", os.path.join(raw, "colmap/dense/sparse_txt"),
                "--images", os.path.join(raw, "colmap/dense/images"),
                "--out", os.path.join(built, "decompose.vply"),
                "--env-out", os.path.join(built, "env_sh.json"),
                "--gpu", "0", *extra]
    if stage == "label":
        # rewrites the per-Gaussian `label` column on decompose.vply IN PLACE (before
        # export). Geometry is untouched (COLMAP frame; conversion stays in export).
        return [sys.executable, "-m", "precompute.stages.label",
                "--in", os.path.join(built, "decompose.vply"),
                "--out", os.path.join(built, "decompose.vply"), *extra]
    if stage == "export":
        # If decompose is part of THIS run, export consumes its solved attributes
        # (M2 relightable asset); otherwise export stays on the M1 neutral path.
        decompose_args = (["--from-decompose", os.path.join(built, "decompose.vply"),
                           "--env-sh", os.path.join(built, "env_sh.json")]
                          if with_decompose else [])
        return [sys.executable, "-m", "precompute.stages.export",
                "--in", os.path.join(built, "train_base.ply"),
                "--out", os.path.join(built, "asset.vply"), *decompose_args, *extra]
    if stage == "transmission":
        # operates on the BUILT asset.vply (post-export). `trans` is a per-Gaussian scalar
        # (no coordinate conversion), so rewriting it in place after export is frame-safe.
        return [sys.executable, "-m", "precompute.stages.transmission",
                "--in", os.path.join(built, "asset.vply"),
                "--out", os.path.join(built, "asset.vply"), *extra]
    raise ValueError(f"unknown/unimplemented stage: {stage}")


def run_asset(name, stages, gpu, extra_by_stage, built_root):
    env = dict(os.environ)
    env["CUDA_VISIBLE_DEVICES"] = str(gpu)
    env.setdefault("CUDA_HOME", env.get("CONDA_PREFIX", ""))
    env.setdefault("TORCH_CUDA_ARCH_LIST", "8.6")
    # nvidia-smi / --gpus indexes are PCI order; force it so CUDA_VISIBLE_DEVICES=N is that GPU
    # (an inherited FASTEST_FIRST must not survive).
    env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
    # The `label` stage operates ON decompose.vply, so ANY run that includes label must
    # also drive export from decompose (--from-decompose + --env-sh) — otherwise export
    # takes the neutral train_base path, blankets --label, and silently discards the
    # labels. This makes the realistic re-run `--stages label,export,transmission` (skip
    # the hours-long decompose) reach the asset. `--stages all` stays True; a lone
    # `--stages export` stays neutral (back-compat). If label runs without decompose.vply
    # present, the label stage fails-closed first (it reads decompose.vply before export).
    with_decompose = _with_decompose(stages)
    for stage in stages:
        cmd = _cmd(stage, name, gpu, extra_by_stage.get(stage, []), built_root,
                   with_decompose=with_decompose)
        print(f"\n=== [{name}] stage={stage} gpu={gpu} ===\n{' '.join(cmd)}", flush=True)
        t = time.time()
        r = subprocess.run(cmd, env=env, cwd=REPO)
        if r.returncode != 0:
            print(f"!!! [{name}] stage {stage} FAILED (rc={r.returncode})", flush=True)
            return False
        print(f"=== [{name}] stage {stage} ok ({time.time()-t:.0f}s) ===", flush=True)
    return True

PROBE_INTERVAL_S = 2.0   # min seconds between GPU idle probes (tests shrink this)
POLL_S = 0.05
PIPE_DRAIN_S = 2.0       # after a stage exits, wait this long for its output pump before abandoning it
BUSY_LOG_S = 30.0        # per-GPU min seconds between repeated "busy; skipped" log lines
_print_lock = threading.Lock()


class _Terminated(BaseException):
    """Raised from the SIGTERM handler so the finally-block can reap children."""


def _probe_gpus():
    """{gpu_index: (memory_used_mb, util_pct)}. RUN_GPU_PROBE = executable script (or .py,
    run with this interpreter) printing the nvidia-smi csv; else nvidia-smi itself."""
    probe = os.environ.get("RUN_GPU_PROBE")
    if probe:
        cmd = [sys.executable, probe] if probe.endswith(".py") else [probe]
    else:
        cmd = ["nvidia-smi", "--query-gpu=index,memory.used,utilization.gpu",
               "--format=csv,noheader,nounits"]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True).stdout
    res = {}
    for line in out.splitlines():
        if line.strip():
            i, m, u = (x.strip() for x in line.split(","))
            res[int(i)] = (float(m), float(u))
    return res


def _gpu_idle(gpu, probe, idle_mem, idle_util, baseline=None):
    """Idle = memory.used <= idle_mem (absolute) and util <= idle_util. With `baseline`
    ({gpu: mem_mb} sampled before anything was started) the memory limit is baseline+idle_mem,
    so a display GPU that idles at several GB is usable. Unknown GPU / no baseline = not idle."""
    if gpu not in probe:        # unknown GPU: fail closed
        return False
    mem, util = probe[gpu]
    limit = idle_mem
    if baseline is not None:
        if gpu not in baseline:
            return False
        limit = baseline[gpu] + idle_mem
    return mem <= limit and util <= idle_util


def _pump(proc, prefix):
    for raw in iter(proc.stdout.readline, b""):
        with _print_lock:
            sys.stdout.write(f"{prefix} {raw.decode(errors='replace')}")
            if not raw.endswith(b"\n"):
                sys.stdout.write("\n")
            sys.stdout.flush()


def _kill_group(pgid, sig):
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _group_exists(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:      # exists but is not ours (reused pgid): never ours to kill
        return False
    return True


def run_parallel(names, stages, gpus, extra_by_stage, built_root,
                 idle_mem=2000, idle_util=20, wait_s=600.0, results=None, use_baseline=False):
    """One slot per GPU, one asset per slot at a time. Returns {asset: rc} (rc -1 = never
    started because no GPU became idle within wait_s). `results` (optional dict) is filled in
    place, so a caller still has the ledger when SIGTERM/Ctrl-C propagates out after cleanup."""
    gpus = list(dict.fromkeys(gpus))
    with_decompose = _with_decompose(stages)
    slots = {g: None for g in gpus}      # gpu -> dict(name, si, proc, thread, t)
    pending = collections.deque(names)
    results = {} if results is None else results
    sig = {"defer": False, "pending": None}   # signal deferral across Popen+registration
    last_log = {}                        # key -> monotonic time of last rate-limited log line
    last_probe = None
    stall_since = None
    baseline = {} if use_baseline else None   # gpu -> memory.used from the FIRST good probe
    groups = set()                       # pgid of EVERY stage ever started (finished ones too)
    env_base = dict(os.environ)
    env_base.setdefault("CUDA_HOME", env_base.get("CONDA_PREFIX", ""))
    env_base.setdefault("TORCH_CUDA_ARCH_LIST", "8.6")
    # nvidia-smi indexes by PCI bus order; CUDA's default is fastest-first. FORCE it (an inherited
    # FASTEST_FIRST must not survive) so the GPU we probe is the GPU CUDA_VISIBLE_DEVICES hands
    # the child.
    env_base["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"

    def log_limited(key, msg, file=None):
        now = time.monotonic()
        if key in last_log and now - last_log[key] < BUSY_LOG_S:
            return
        last_log[key] = now
        with _print_lock:
            print(msg, file=file or sys.stdout, flush=True)

    def start_stage(g, slot):
        name, stage = slot["name"], stages[slot["si"]]
        cmd = _cmd(stage, name, g, extra_by_stage.get(stage, []), built_root,
                   with_decompose=with_decompose)
        env = dict(env_base)
        env["CUDA_VISIBLE_DEVICES"] = str(g)
        prefix = f"[{name}@gpu{g}]"
        with _print_lock:
            print(f"\n=== {prefix} stage={stage} ===\n{' '.join(cmd)}", flush=True)
        # SIGTERM/SIGINT are DEFERRED across fork+registration (sig["defer"]): a handler raising
        # between the fork and slot["proc"] would leave the child unrecorded = orphaned.
        sig["defer"] = True
        try:
            try:
                proc = subprocess.Popen(cmd, env=env, cwd=REPO, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, start_new_session=True)
            except OSError as e:
                with _print_lock:
                    print(f"{prefix} cannot start: {e}", flush=True)
                return False
            slot["proc"] = proc          # alone, first: the finally-block can now see the child
            groups.add(proc.pid)         # session leader: pid == pgid, whole run
            slot["t"] = time.time()
        finally:
            sig["defer"] = False
            if sig["pending"] is not None:
                exc, sig["pending"] = sig["pending"], None
                raise exc                # child is recorded: cleanup in run_parallel's finally kills it
        slot["thread"] = threading.Thread(target=_pump, args=(proc, prefix), daemon=True)
        slot["thread"].start()
        return True

    def reap_and_advance(g, slot):
        rc = slot["proc"].poll()
        if rc is None:
            return
        slot["thread"].join(timeout=PIPE_DRAIN_S)
        if slot["thread"].is_alive():
            # a leftover grandchild still holds the pipe: don't hang the whole run on it.
            # (close() would block on the reader's lock; the daemon pump is abandoned.)
            with _print_lock:
                print(f"[run] [{slot['name']}@gpu{g}] stage exited but its output pipe is still "
                      f"held by a leftover process; not waiting", file=sys.stderr, flush=True)
        else:
            slot["proc"].stdout.close()
        name, stage = slot["name"], stages[slot["si"]]
        prefix = f"[{name}@gpu{g}]"
        with _print_lock:
            if rc != 0:
                print(f"!!! {prefix} stage {stage} FAILED (rc={rc})", flush=True)
            else:
                print(f"=== {prefix} stage {stage} ok ({time.time()-slot['t']:.0f}s) ===",
                      flush=True)
        if rc != 0:
            results[name] = rc
            slots[g] = None
        elif slot["si"] + 1 < len(stages):
            slot["si"] += 1
            if not start_stage(g, slot):
                results[name] = 127
                slots[g] = None
        else:
            results[name] = 0
            slots[g] = None

    old_term = signal.getsignal(signal.SIGTERM)
    old_int = signal.getsignal(signal.SIGINT)

    def _on_signal(signum, frame):
        exc = _Terminated() if signum == signal.SIGTERM else KeyboardInterrupt()
        if sig["defer"]:                 # inside the Popen critical section: raise afterwards
            if sig["pending"] is None:
                sig["pending"] = exc
            return
        raise exc

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    try:
        while pending or any(slots.values()):
            for g, slot in slots.items():
                if slot:
                    reap_and_advance(g, slot)
            free = [g for g in gpus if slots[g] is None]
            now = time.monotonic()
            if pending and free and (last_probe is None or now - last_probe >= PROBE_INTERVAL_S):
                last_probe = now
                try:
                    probe = _probe_gpus()
                except Exception as e:  # fail closed: treat every GPU as busy
                    log_limited("probe", f"[run] gpu probe failed ({e}); treating all gpus as busy",
                                sys.stderr)
                    probe = {}
                if baseline is not None and not baseline and probe:
                    # first good probe = before any child of ours exists (children start only
                    # after a good probe): the quiet level of each GPU (e.g. a display's memory)
                    baseline.update({g: probe[g][0] for g in gpus if g in probe})
                started = 0
                for g in free:
                    if not pending:
                        break
                    if not _gpu_idle(g, probe, idle_mem, idle_util, baseline):
                        log_limited(("busy", g), f"[run] gpu {g} busy; skipped this pass")
                        continue
                    last_log.pop(("busy", g), None)   # state change: next busy spell logs again
                    name = pending.popleft()
                    slot = {"name": name, "si": 0}
                    slots[g] = slot
                    started += 1
                    stall_since = None
                    if not start_stage(g, slot):
                        results[name] = 127
                        slots[g] = None
                if pending and not started and not any(slots.values()):
                    # a probe just found EVERY gpu busy/unknown with nothing of ours running:
                    # only now does the stall clock start (not while merely awaiting the next
                    # rate-limited probe of idle GPUs).
                    if stall_since is None:
                        stall_since = time.monotonic()
            if stall_since is not None and (not pending or any(slots.values())):
                stall_since = None
            if (stall_since is not None and pending and not any(slots.values())
                    and time.monotonic() - stall_since > wait_s):
                for name in pending:
                    results[name] = -1
                    print(f"!!! [{name}] not started: no idle GPU within {wait_s:g}s",
                          flush=True)
                pending.clear()
                stall_since = None
            # forget groups of finished stages once nothing is left in them (pgid reuse)
            live_pg = {s["proc"].pid for s in slots.values() if s and s.get("proc")}
            for pg in [x for x in groups if x not in live_pg]:
                if not _group_exists(pg):
                    groups.discard(pg)
            time.sleep(POLL_S)
    finally:
        # cleanup must not be abortable: a 2nd signal during the SIGTERM->SIGKILL grace would
        # skip the kill loop and orphan children that ignore SIGTERM.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        live = [s for s in slots.values() if s and s.get("proc")]
        # EVERY group ever started (finished stages' leftover grandchildren too), not only live
        # leaders; SIGKILL is applied per GROUP after the grace, so a TERM-ignoring grandchild
        # whose leader already died is still killed. Only on an abnormal exit: a normal run
        # leaves leftover processes as it always did.
        interrupted = sys.exc_info()[0] is not None
        targets = set(groups) if interrupted else {s["proc"].pid for s in live}
        for pg in targets:
            _kill_group(pg, signal.SIGTERM)
        deadline = time.time() + 5
        while time.time() < deadline:
            for s in live:
                s["proc"].poll()          # reap leaders (a zombie leader keeps the group "alive")
            if not any(_group_exists(pg) for pg in targets):
                break
            time.sleep(0.05)
        for pg in targets:
            if _group_exists(pg):
                _kill_group(pg, signal.SIGKILL)
        for s in live:
            s["proc"].wait()
            if s.get("thread") and s["thread"].is_alive():   # may be unset / never started
                s["thread"].join(timeout=2)
        signal.signal(signal.SIGTERM, old_term)
        signal.signal(signal.SIGINT, old_int)
    return results


def _finite_min_psnr_drop(s):
    # same idea as precompute/core/cli_types.finite_float_flag (not imported: run.py is a
    # standalone script); reject BEFORE earlier stages burn GPU time and decompose refuses.
    try:
        v = float(s)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"--min-psnr-drop must be a finite number, got {s!r}")
    if not math.isfinite(v):
        raise argparse.ArgumentTypeError(f"--min-psnr-drop must be finite, got {s!r}")
    return v


def _ingest_refusal(name, stages):
    """T18b: message if ingest REFUSED this raw workspace (marker / passed:false / corrupt
    metrics) and this run would consume it (train_base/decompose without a re-ingest), else None."""
    if "ingest" in stages or not any(s in ("train_base", "decompose") for s in stages):
        return None
    # script mode puts only precompute/ on sys.path; the stage subprocesses get the repo root
    # via cwd=REPO, this in-process import needs it explicitly (T51 / A3-01).
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from precompute.stages.ingest import refusal_reason
    why = refusal_reason(os.path.join(RAW, name))
    return f"refusing: [{name}] {why}; re-run with --stages ingest,... after fixing it" if why else None


def main():
    if REPO not in sys.path:     # script mode puts only precompute/ on sys.path
        sys.path.insert(0, REPO)
    from precompute.core.cli_types import finite_float_flag, positive_finite_float_flag

    def _nonneg(flag):
        base = finite_float_flag(flag)

        def _conv(s):
            v = base(s)
            if v < 0:
                raise argparse.ArgumentTypeError(f"{flag} must be >= 0, got {s!r}")
            return v
        return _conv
    _positive = positive_finite_float_flag
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", help="asset name under assets/raw/")
    ap.add_argument("--all-assets", action="store_true")
    ap.add_argument("--stages", default="all",
                    help="'all' or a comma list; must be in pipeline order "
                         f"({','.join(STAGE_ORDER)}), each at most once (out-of-order/duplicate is rejected)")
    ap.add_argument("--gpu", type=int, default=0)
    ap.add_argument("--gpus", default="0", help="comma list for --all-assets round-robin")
    ap.add_argument("--parallel", action="store_true",
                    help="--all-assets: true one-process-per-GPU concurrent dispatch with a "
                         "per-GPU idle check (default: sequential rotation)")
    ap.add_argument("--gpu-idle-mem-mb", type=_nonneg("--gpu-idle-mem-mb"), default=2000,
                    help="--parallel: a GPU with memory.used above this MB is skipped (default 2000; "
                         "a GPU driving a display idles higher, see --gpu-idle-baseline)")
    ap.add_argument("--gpu-idle-util", type=_nonneg("--gpu-idle-util"), default=20,
                    help="--parallel: a GPU with utilization.gpu above this %% is skipped (default 20)")
    ap.add_argument("--gpu-idle-baseline", action="store_true",
                    help="--parallel: judge memory against what each GPU used at start (first "
                         "successful probe, before any stage of ours): idle = memory.used <= "
                         "baseline + --gpu-idle-mem-mb. For a desktop GPU that runs a display "
                         "(~4 GB idle). Start it while the GPUs are quiet; on a shared box leave it "
                         "off (default: absolute threshold, fail closed)")
    ap.add_argument("--gpu-wait-s", type=_positive("--gpu-wait-s"), default=600,
                    help="--parallel: once a probe finds every GPU busy and nothing of ours runs, "
                         "remaining assets fail after this many seconds (default 600; finite, > 0)")
    ap.add_argument("--neutral", action="store_true",
                    help="export: allow a lone `export` to overwrite a decompose-built "
                         "(relightable) asset with the M1 neutral placeholder (default: refuse)")
    ap.add_argument("--steps", type=int, help="train_base steps override (must be > 0)")
    ap.add_argument("--min-psnr", type=float,
                    help="train_base: fail if held-out PSNR falls below this (dB); "
                         "default = train_base's own floor. Used by smoke.sh for a "
                         "step-count-appropriate gate.")
    # decompose knobs (M2b); omit = decompose defaults
    ap.add_argument("--pbr-iteration", type=int,
                    help="decompose: stage-1 (normal) iters; stage-2 (material) is the rest.")
    ap.add_argument("--iterations", type=int,
                    help="decompose: total optimization iterations.")
    ap.add_argument("--min-psnr-drop", type=_finite_min_psnr_drop,
                    help="decompose: held-out re-render gate (FAIL if PSNR < train_base "
                         "PSNR - this). Omitting it leaves decompose's default gate ON "
                         "(1.5 dB, invariant #8); pass a large value to effectively disable.")
    # train_base densification / budget knobs (perf-budget); omit = uncapped default
    ap.add_argument("--max-gaussians", type=int,
                    help="train_base: HARD cap on the Gaussian count.")
    ap.add_argument("--grow-grad2d", type=float,
                    help="train_base: DefaultStrategy.grow_grad2d override.")
    ap.add_argument("--refine-stop-iter", type=int,
                    help="train_base: DefaultStrategy.refine_stop_iter override.")
    # export floater-prune knobs (perf-budget); omit = prune OFF (byte-unchanged)
    ap.add_argument("--prune-opacity", type=float,
                    help="export: drop Gaussians with sigmoid(opacity) below this.")
    ap.add_argument("--prune-scale-std", type=float,
                    help="export: drop blown-up blobs (log-max-scale > median+N*std).")
    ap.add_argument("--prune-isolation-std", type=float,
                    help="export: drop isolated splats (kNN dist > median+N*std).")
    ap.add_argument("--prune-isolation-k", type=int,
                    help="export: k for the isolation kNN test (default 4).")
    # label knobs (M3 material classifier); omit = stage defaults (up=-y, percentile bands)
    ap.add_argument("--label-up-axis", dest="label_up_axis",
                    help="label: world-up axis in the COLMAP decompose frame (default -y).")
    # transmission knobs (M3); omit = stage defaults (leaf/grass 0.5)
    ap.add_argument("--trans-leaf", type=float,
                    help="transmission: constant trans for leaf (label 2) gaussians [0,1].")
    ap.add_argument("--trans-grass", type=float,
                    help="transmission: constant trans for grass (label 1) gaussians [0,1].")
    ap.add_argument("--out-root", default=None,
                    help="write built outputs under <out-root>/<name>/ instead of assets/built/<name>/ "
                         "(default), e.g. a gitignored scratch dir for smoke/CI. A relative path "
                         "resolves against the CALLER's cwd (changed in 0.34.0; was the repo root).")
    ap.add_argument("--video", help="ingest: source clip (else found by asset token); relative path = CALLER's cwd")
    ap.add_argument("--fps", type=int, help="ingest: frame extraction rate (must be > 0)")
    # strict: unknown flags are a hard error (a typo must not silently become a
    # different experiment). argparse exits nonzero with a clear message.
    args = ap.parse_args()
    if args.asset is not None and args.all_assets:
        ap.error("argument --asset: not allowed with argument --all-assets")
    if args.parallel and not args.all_assets:
        ap.error("--parallel requires --all-assets")

    if args.asset is not None:
        args.asset = _normalize_asset(args.asset)

    stages = STAGE_ORDER if args.stages == "all" else args.stages.split(",")
    for s in stages:
        if s not in STAGE_ORDER:
            sys.exit(f"stage '{s}' not implemented yet (have: {STAGE_ORDER})")
    # Reject (don't silently reorder): stages are data-dependent (transmission rewrites
    # export's asset.vply), and a mis-ordered list is more likely a typo than intent;
    # same strictness as unknown flags. Duplicates are rejected too (not increasing).
    idx = [STAGE_ORDER.index(s) for s in stages]
    for a, b, s in zip(idx, idx[1:], stages[1:]):
        if a == b:
            sys.exit(f"--stages: stage '{s}' is listed twice; each stage at most once")
    if any(b <= a for a, b in zip(idx, idx[1:])):
        sys.exit(f"--stages {','.join(stages)} is out of order; stages must follow "
                 f"pipeline order, each at most once: {','.join(STAGE_ORDER)}")
    # explicit None check (NOT `or`): --out-root "" must not silently fall back to
    # the TRACKED assets/built and dirty the tree — reject an empty string instead.
    if args.out_root is not None and args.out_root.strip() == "":
        sys.exit("--out-root must not be empty (omit it for the default assets/built)")
    # T56/A4-01: stage children run with cwd=REPO, so resolve every user path argument ONCE,
    # relative to the CALLER's cwd, and hand the absolute path to pre-checks AND children.
    built_root = os.path.abspath(args.out_root) if args.out_root is not None else BUILT
    for flag, val in (("--steps", args.steps), ("--fps", args.fps)):
        if val is not None and val <= 0:
            sys.exit(f"{flag} must be > 0 (got {val})")
    ingest_extra = []
    if args.video:
        ingest_extra += ["--video", os.path.abspath(args.video)]
    if args.fps is not None:
        ingest_extra += ["--fps", str(args.fps)]
    train_base_extra = []
    if args.steps is not None:
        train_base_extra += ["--steps", str(args.steps)]
    if args.min_psnr is not None:
        train_base_extra += ["--min-psnr", str(args.min_psnr)]
    if args.max_gaussians is not None:
        train_base_extra += ["--max-gaussians", str(args.max_gaussians)]
    if args.grow_grad2d is not None:
        train_base_extra += ["--grow-grad2d", str(args.grow_grad2d)]
    if args.refine_stop_iter is not None:
        train_base_extra += ["--refine-stop-iter", str(args.refine_stop_iter)]
    decompose_extra = []
    if args.pbr_iteration is not None:
        decompose_extra += ["--pbr-iteration", str(args.pbr_iteration)]
    if args.iterations is not None:
        decompose_extra += ["--iterations", str(args.iterations)]
    if args.min_psnr_drop is not None:
        decompose_extra += ["--min-psnr-drop", str(args.min_psnr_drop)]
    export_extra = []
    if args.prune_opacity is not None:
        export_extra += ["--prune-opacity", str(args.prune_opacity)]
    if args.prune_scale_std is not None:
        export_extra += ["--prune-scale-std", str(args.prune_scale_std)]
    if args.prune_isolation_std is not None:
        export_extra += ["--prune-isolation-std", str(args.prune_isolation_std)]
    if args.prune_isolation_k is not None:
        export_extra += ["--prune-isolation-k", str(args.prune_isolation_k)]
    label_extra = []
    if args.label_up_axis is not None:
        label_extra += ["--up-axis", str(args.label_up_axis)]
    transmission_extra = []
    if args.trans_leaf is not None:
        transmission_extra += ["--trans-leaf", str(args.trans_leaf)]
    if args.trans_grass is not None:
        transmission_extra += ["--trans-grass", str(args.trans_grass)]
    extra = {"ingest": ingest_extra, "train_base": train_base_extra,
             "decompose": decompose_extra, "label": label_extra, "export": export_extra,
             "transmission": transmission_extra}

    if args.neutral and "export" not in stages:
        print("[run] warning: --neutral has no effect without `export` in --stages",
              file=sys.stderr)

    if args.all_assets:
        if not os.path.isdir(RAW):
            sys.exit(f"--all-assets: raw directory not found: {RAW}")
        names = sorted(d for d in os.listdir(RAW)
                       if os.path.isdir(os.path.join(RAW, d, "colmap/dense/sparse_txt")))
        try:
            gpus = [int(g) for g in args.gpus.split(",")]
        except ValueError:
            gpus = []
        if not gpus:
            sys.exit(f"--gpus must be a comma list of integers, e.g. 0,1 (got {args.gpus!r})")
        if not names:
            sys.exit(f"--all-assets found no assets under {RAW} "
                     f"(need <name>/colmap/dense/sparse_txt)")
        if not args.neutral:
            msgs = [m for m in (_export_overwrite_refusal(n, stages, built_root)
                                for n in names) if m]
            if msgs:
                sys.exit("\n".join(msgs))
        refused = {n: m for n in names if (m := _ingest_refusal(n, stages))}
        if refused:
            print("[run] SKIPPING ingest-refused assets (exit will be nonzero):\n  "
                  + "\n  ".join(refused.values()), file=sys.stderr, flush=True)
            names = [n for n in names if n not in refused]
        print(f"[run] {len(names)} assets over gpus {gpus}: {names}")
        if args.parallel:
            res, interrupted = {}, None
            try:
                run_parallel(names, stages, gpus, extra, built_root, args.gpu_idle_mem_mb,
                             args.gpu_idle_util, args.gpu_wait_s, results=res,
                             use_baseline=args.gpu_idle_baseline)
            except _Terminated:      # children already reaped by run_parallel's finally
                interrupted = 143
            except KeyboardInterrupt:
                interrupted = 130
            bad = {n: rc for n, rc in res.items() if rc != 0}
            if interrupted:
                print(f"[run] interrupted (exit {interrupted}); child process groups killed",
                      file=sys.stderr, flush=True)
            for n in names:
                if n in res:
                    print(f"[run] {n}: {'ok' if n not in bad else 'FAILED rc=%s' % bad[n]}")
                else:
                    print(f"[run] {n}: not completed (interrupted)" if interrupted else
                          f"[run] {n}: FAILED rc=None")
            sys.exit(interrupted or (1 if bad or refused else 0))
        # simple sequential round-robin (one asset per gpu at a time)
        ok = not refused
        for i, name in enumerate(names):
            ok = run_asset(name, stages, gpus[i % len(gpus)], extra, built_root) and ok
        sys.exit(0 if ok else 1)

    if not args.asset:
        sys.exit("specify --asset <name> or --all-assets")
    # Only stages that READ raw (ingest/train_base/decompose) require the raw
    # workspace; export-only (a built/ reader) must work on a checkout where raw
    # was cleaned.
    if any(s in ("ingest", "train_base", "decompose") for s in stages):
        raw_dir = os.path.join(RAW, args.asset)
        if not os.path.isdir(raw_dir):
            sys.exit(f"asset raw workspace not found: {raw_dir}\n"
                     f"(pass a name that exists under {RAW}/, e.g. --asset <name>)")
    msg = _ingest_refusal(args.asset, stages)
    if msg:
        sys.exit(msg)
    if not args.neutral:
        msg = _export_overwrite_refusal(args.asset, stages, built_root)
        if msg:
            sys.exit(msg)
    sys.exit(0 if run_asset(args.asset, stages, args.gpu, extra, built_root) else 1)


if __name__ == "__main__":
    main()
