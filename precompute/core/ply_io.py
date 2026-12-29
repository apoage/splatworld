"""Binary PLY reader/writer — THE only place that touches PLY bytes (CLAUDE.md).

Handles two formats:
  * the extended `splat_relight_schema N` asset (read/write) — our contract;
  * vanilla 3DGS PLY (read only) — to ingest train_base / third-party splats
    (f_dc/f_rest/opacity/scale/rot) into `decompose`.

Also the single home of the COLMAP->Godot coordinate conversion. Per CLAUDE.md
the conversion is *applied* exactly once (in `export`) but its matrix is
*documented and implemented* here.

Pure numpy; no third-party PLY lib, so the on-disk header is exactly ours.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import os
import re
import signal
import threading
import time
import _thread
import uuid

import numpy as np

from . import schema
from .geometry_gate import quat_problems
# SH degree-0 helpers live in gaussmath (single home); re-exported here so the
# long-standing `ply_io.sh0_to_rgb` / `ply_io.SH_C0` call sites keep working.
from .gaussmath import SH_C0, sh0_to_rgb, rgb2sh, rotmat_to_quat  # noqa: F401
# HEADER parsing lives in the stdlib-only `ply_header` so Blender's bundled interpreter
# (no numpy) can share the SAME parser — see that module's docstring. This file still owns
# every PLY *byte* read/write; only the header half is delegated, so there is exactly one
# header implementation, not a mirrored copy.
from .ply_header import PLY_TO_NP as _PLY_TO_NP, parse_header as _parse_header  # noqa: F401

# --- PLY <-> numpy type maps --------------------------------------------------
_NP_KIND_TO_PLY = {"f4": "float", "u1": "uchar", "f8": "double", "i4": "int", "u4": "uint"}


def _ply_prop_name(np_type: str) -> str:
    return _NP_KIND_TO_PLY[np_type]


# --- COLMAP -> Godot coordinate conversion ------------------------------------
# COLMAP/OpenCV world : x-right, y-down, z-forward.
# Godot/OpenGL world  : x-right, y-up,   z-back (-Z is forward).
# The change of basis is a sign flip on Y and Z:
#
#     M = diag(1, -1, -1)
#
# det(M) = +1, so M is a PROPER rotation (180 deg about X). That matters:
#   * positions / normals: p' = M @ p
#   * covariance rotation quaternions transform cleanly by left-multiplying with
#     the quaternion of M (a reflection, det=-1, could not). q(M) = (w=0,x=1,y=0,z=0).
# NOTE (verified 2026-07-12, see docs/decisions.md for the full analysis):
# This matrix is the PURE COLMAP->Godot change of basis. Since 2026-07-13 the
# single exported conversion is C = M @ R_align, where R_align (ground-alignment,
# core/orient.py) is a proper rotation in the COLMAP frame that carries the
# estimated world-up onto Godot +Y. The invariant is intact: still exactly ONE
# transform, composed here and applied once in `export`. R_align=None reproduces
# the pure M path byte-for-byte (the `--no-align` export). The env-SH sidecar is
# rotated by the SAME C (core/sh_env.rotate_env_sh) so the light rotates with the
# asset; the M-only sign flip (sh_env.flip_env_sh_colmap_to_godot) is kept for the
# no-align path. GDGS layers two of its own transforms at IMPORT/NODE
# time that we do NOT (and mostly cannot) compensate for here:
#   * centering: the importer subtracts the point-cloud centroid and discards it
#     (gaussian_resource_builder.gd) — a rigid translation. The asset's absolute
#     world position is therefore lost; the GaussianSplatNode transform is
#     authoritative for placement (benign for M4 carpet scatter, which sets node
#     transforms explicitly).
#   * a default -180 deg Z correction (gaussian_splat_node.gd) applied to a node
#     ONLY while its basis is identity, and SKIPPED once a scatter/rotation basis
#     is set. With this export matrix + that default correction on an identity
#     node the net COLMAP->render map is diag(-1,1,-1) (180 deg about Y): UP is
#     preserved (foliage renders upright, matching the M1 eyeball renders) but
#     azimuth is yaw-flipped 180 deg — invisible under orbit, but an inconsistency
#     between identity-basis and scatter-basis instances that M4 must resolve on
#     the Godot node side (explicit transforms), not by re-deriving this matrix.
# No export-time compensation is applied or needed for M1; do NOT patch Godot-side.
COLMAP_TO_GODOT = np.diag([1.0, -1.0, -1.0]).astype(np.float32)
_Q_M = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)  # (w,x,y,z) of 180 deg about X


def _quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Hamilton product of (...,4) quats in (w,x,y,z) order."""
    aw, ax, ay, az = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    bw, bx, by, bz = b[..., 0], b[..., 1], b[..., 2], b[..., 3]
    return np.stack([
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    ], axis=-1)


def colmap_to_godot(xyz: np.ndarray, normal: np.ndarray | None, rot_wxyz: np.ndarray | None,
                    R_align: np.ndarray | None = None):
    """Apply the single COLMAP->Godot conversion once. Returns (xyz', normal',
    rot') with the same shapes given.

    R_align (3x3 proper rotation in the COLMAP frame, from core/orient.py) is
    composed into the conversion: C = M @ R_align. R_align=None (default) is the
    pure axis-relabel path and is byte-identical to the pre-alignment export — it
    uses the exact prior constants (COLMAP_TO_GODOT, _Q_M), not C=M@I."""
    if R_align is None:
        C = COLMAP_TO_GODOT               # float32; exact prior path
        q_conv = _Q_M                     # float32; (w,x,y,z) of 180deg about X
    else:
        R_align = np.asarray(R_align, dtype=np.float64).reshape(3, 3)
        C64 = COLMAP_TO_GODOT.astype(np.float64) @ R_align   # det = +1
        q_conv = rotmat_to_quat(C64).astype(np.float32)      # quaternion OF the full C
        C = C64.astype(np.float32)
    xyz_g = xyz @ C.T
    normal_g = None if normal is None else (normal @ C.T)
    rot_g = None
    if rot_wxyz is not None:
        q = np.broadcast_to(q_conv, rot_wxyz.shape)
        rot_g = _quat_mul(q, rot_wxyz)
    return xyz_g, normal_g, rot_g


# --- Extended asset container -------------------------------------------------
@dataclass
class AssetGaussians:
    xyz: np.ndarray        # (N,3) f32
    scale: np.ndarray      # (N,3) f32  (3DGS log-scale)
    rot: np.ndarray        # (N,4) f32  (w,x,y,z)
    opacity: np.ndarray    # (N,)  f32  (3DGS logit)
    albedo: np.ndarray     # (N,3) f32  (linear, SH deg0 only)
    normal: np.ndarray     # (N,3) f32  (unit)
    rough: np.ndarray      # (N,)  f32  [0,1]
    trans: np.ndarray      # (N,)  f32  [0,1]
    label: np.ndarray      # (N,)  u8
    basis: np.ndarray | None = None   # (N, n_basis, 3) f32 or None
    # v2: additive emissive radiance (unlit), >= 0 unbounded. None => treated as zeros
    # on write (v1 callers pass nothing); read_asset_ply always returns a concrete array
    # (zeros for v1 files that carry no emission columns).
    emission: np.ndarray | None = None   # (N,3) f32 or None

    @property
    def count(self) -> int:
        return int(self.xyz.shape[0])

    @property
    def n_basis(self) -> int:
        return 0 if self.basis is None else int(self.basis.shape[1])


# --- header helpers -----------------------------------------------------------
# `_parse_header` / `_PLY_TO_NP` are imported from `ply_header` at the top of this file
# (stdlib-only, so the Blender addon shares the identical parser). Kept under the original
# private names so every existing call site here is unchanged.


def _read_structured(path: str):
    with open(path, "rb") as f:
        props, n, offset, comments = _parse_header(f)
        dt = np.dtype([(name, npt) for name, npt in props])
        f.seek(offset)
        arr = np.fromfile(f, dtype=dt, count=n)
    if arr.shape[0] != n:
        raise ValueError(f"expected {n} vertices, read {arr.shape[0]}")
    return arr, [p[0] for p in props], comments


def _schema_version_from_comments(comments) -> int | None:
    """Return N from a `splat_relight_schema N` header comment, or None if absent.
    Raises ValueError if the marker is present but malformed."""
    for c in comments:
        parts = c.split()
        if parts and parts[0] == "splat_relight_schema":
            if len(parts) != 2:
                raise ValueError(f"malformed schema header comment: {c!r}")
            try:
                return int(parts[1])
            except ValueError:
                raise ValueError(f"malformed schema version in header comment: {c!r}")
    return None


# --- atomic publish -----------------------------------------------------------
# Asset/PLY writers go through here (A2-01/A2-02; NOT metrics_ingest.json / metrics_clean.json = plain non-atomic open("w"); ingest's marker has its own tmp+replace): the new bytes land in a tmp file
# in the SAME directory (same filesystem => os.replace is atomic), are flushed + fsync'd,
# and only then replace the target (then the parent dir is fsync'd, best-effort). On ANY
# exception (incl. SIGTERM -> SystemExit, see _sigterm_guard) the tmp is removed and the
# prior target is left byte-identical. A SIGKILL can still strand a `.*.tmp`, never a
# damaged target; the next write to the same target reaps tmps of DEAD pids (reap_stale_tmps).
_TMP_RE = re.compile(r"^\.(?P<base>.+)\.(?P<pid>[0-9]{1,7})\.[0-9a-f]{8}\.tmp$")
_STAGING: set = set()       # abs paths of AtomicPublish tmps: atomic_open writes them in place
_SYNCED: set = set()        # staged tmps already fsync'd by atomic_open


def _pid_dead(pid: int) -> bool:
    if pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:          # ESRCH
        return True
    except (OSError, OverflowError, ValueError):   # EPERM / out-of-range pid: exists or
        return False                                # unknown -> never touch
    return False


def reap_stale_tmps(path) -> int:
    """Delete `.<basename(path)>.<pid>.<8hex>.tmp` siblings whose pid is DEAD. Only the exact
    tmp pattern of THIS target is considered; a live pid's tmp is never touched."""
    d, base = os.path.split(os.path.abspath(os.fspath(path)))
    n = 0
    try:
        names = os.listdir(d)
    except OSError:
        return 0
    for name in names:
        m = _TMP_RE.match(name)
        if m and m.group("base") == base and _pid_dead(int(m.group("pid"))):
            try:
                os.unlink(os.path.join(d, name))
                n += 1
            except OSError:
                pass
    return n


def _tmp_path_for(path) -> str:
    reap_stale_tmps(path)
    d, base = os.path.split(os.path.abspath(os.fspath(path)))
    return os.path.join(d, f".{base}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")


def _remove_quiet(p) -> None:
    try:
        os.unlink(p)
    except FileNotFoundError:
        pass


def _fsync(f) -> None:
    f.flush()
    os.fsync(f.fileno())


def _fsync_dir(path) -> None:
    """Best-effort fsync of the parent dir so the rename survives power loss. Filesystems
    that refuse a dir open/fsync are ignored. (Durability is untestable here.)"""
    try:
        fd = os.open(os.path.dirname(os.path.abspath(os.fspath(path))), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _replace(tmp, final) -> None:
    os.replace(tmp, final)
    _fsync_dir(final)


class Terminated(SystemExit):
    """Raised by the SIGTERM guard (exit code 128+signum, i.e. 143). A distinct SystemExit
    subclass so callers that treat a plain SystemExit as a gate refusal can tell a
    TERMINATION apart and re-raise it untouched."""


class _sigterm_guard:
    """While active, SIGTERM raises Terminated(143) so the normal cleanup (`except
    BaseException`) removes the tmp. Installed only by the main thread and only over the
    default handler (never overrides a caller's own, incl. SIG_IGN); nestable; restored on
    release. Only MAIN-thread holds install/restore the handler (counted separately), so a
    worker thread's acquire/release interleaved with the main thread's can never leave the
    handler installed (a worker can't call signal.signal). Bookkeeping is under a lock."""
    _lock = threading.RLock()   # DEAD WEIGHT, kept as defence in depth (T45d/R51-03): only
                                # the main thread ever takes it (acquire/release return early
                                # for other threads, __del__ never takes it), so a plain Lock
                                # behaves identically (mutation-proved: no test distinguishes).
    _main_depth = 0
    _prev = None
    _pending = []               # the single-use SIGTERM token: a SIGTERM was DEFERRED while
                                # AtomicPublish.__del__ ran (handler) and is not yet honoured. At most one
                                # token exists (a 2nd deferred SIGTERM coalesces into it). It is CONSUMED
                                # with list.pop() -- atomic under the GIL, no check-then-act window -- by
                                # exactly one of: the delayed re-send (then it kills), acquire/release
                                # (then they raise Terminated), or the handler (clears it). A SIGTERM is
                                # therefore honoured exactly once even if release() races the re-send.

    @classmethod
    def _take_pending(cls) -> bool:
        """Atomically consume the single-use token; True iff THIS caller took it."""
        try:
            cls._pending.pop()
        except IndexError:
            return False
        return True
    _orphans = []               # one entry per dropped un-committed publish holding a main hold;
                                # list.append is atomic, so any thread's __del__ may add (lock-free)

    @classmethod
    def _drain_orphans(cls) -> None:
        """Main thread, under _lock: reclaim the holds of dropped (never committed/aborted)
        publishes so depth is never stranded and the handler is restored (R51-02)."""
        n = 0
        while cls._orphans:
            try:
                cls._orphans.pop()
            except IndexError:
                break
            n += 1
        if n:
            cls._main_depth = max(0, cls._main_depth - n)
            cls._restore_if_idle()

    @classmethod
    def _restore_if_idle(cls) -> None:
        if cls._main_depth == 0 and cls._prev is not None:
            try:
                signal.signal(signal.SIGTERM, cls._prev)
            except (ValueError, OSError):
                pass
            cls._prev = None

    @staticmethod
    def _send_sigterm_later() -> None:
        time.sleep(0.005)               # let the finalizer return first
        if not _sigterm_guard._take_pending():
            return                      # already honoured (release/acquire/handler took the token)
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        except BaseException:
            pass

    @classmethod
    def _redeliver(cls) -> None:
        """Called by the guard handler when SIGTERM landed while AtomicPublish.__del__ was on the
        stack (raising there would be swallowed by the interpreter): record the single-use `_pending` token
        and have a raw `_thread` (no threading-module locks, so safe from a handler/finalizer)
        re-send SIGTERM a few ms later, once the finalizer has returned. The re-send consumes the
        single-use token BEFORE it kills and is skipped if release/acquire/handler took it
        meanwhile, so one SIGTERM is honoured once (no check-then-kill window). A second deferred
        SIGTERM while a token is outstanding coalesces into it (no second token, no second
        thread). No guard lock, no disposition change: the guard handler (or, if already
        restored, the default action) takes the re-sent signal. Runs only under the __del__
        frame, where a nested SIGTERM defers again, so it cannot raise Terminated."""
        try:
            if cls._pending:
                return                  # a re-send is already outstanding: coalesce
            cls._pending.append(1)
            _thread.start_new_thread(cls._send_sigterm_later, ())
        except BaseException:
            pass

    @classmethod
    def acquire(cls) -> bool:
        """Returns a token (True = a main-thread hold) to pass back to release()."""
        if threading.current_thread() is not threading.main_thread():
            return False
        if cls._take_pending():
            raise Terminated(128 + signal.SIGTERM)
        with cls._lock:
            cls._drain_orphans()
            if cls._main_depth == 0:
                cls._prev = None
                try:
                    if signal.getsignal(signal.SIGTERM) == signal.SIG_DFL:
                        cls._prev = signal.signal(signal.SIGTERM, cls._handler)
                except (ValueError, OSError):
                    cls._prev = None
            cls._main_depth += 1
        return True

    @classmethod
    def release(cls, token: bool = True) -> None:
        if not token:
            return
        with cls._lock:
            cls._drain_orphans()
            cls._main_depth = max(0, cls._main_depth - 1)
            cls._restore_if_idle()
        if threading.current_thread() is threading.main_thread() and cls._take_pending():
            # a Terminated was swallowed in a finalizer while this hold was live (R51-01b):
            # state is already consistent above, so honour it now
            raise Terminated(128 + signal.SIGTERM)

    @staticmethod
    def _handler(signum, frame):
        code, f = AtomicPublish.__del__.__code__, frame
        while f is not None:
            if f.f_code is code:
                # interrupted anywhere under the finalizer (incl. its first bytecodes, before
                # any try is entered): raising would be swallowed by the interpreter, so
                # defer -- flag + a delayed re-send from a raw thread (see _redeliver)
                _sigterm_guard._redeliver()
                return
            f = f.f_back
        # this signal IS the honour: clear a deferred flag so the backstop (and the pending
        # re-send, which checks it) cannot honour the same SIGTERM a second time (T45e/F2)
        _sigterm_guard._take_pending()
        raise Terminated(128 + signum)


@contextmanager
def atomic_open(path, mode: str = "wb"):
    """`with atomic_open(p) as f:` -- write to a same-dir tmp, fsync, os.replace onto `p`
    when the block exits cleanly; on any exception remove the tmp, re-raise, and leave
    `p` untouched. Never leaves a tmp behind on success or failure.
    If `p` is itself a tmp staged by AtomicPublish, write it IN PLACE (one tmp, one fsync;
    AtomicPublish owns the replace/cleanup)."""
    key = os.path.abspath(os.fspath(path))
    if key in _STAGING:
        with open(path, mode) as f:
            yield f
            _fsync(f)
        _SYNCED.add(key)
        return
    token = _sigterm_guard.acquire()
    try:
        tmp = _tmp_path_for(path)
        try:
            with open(tmp, mode) as f:
                yield f
                _fsync(f)
            _replace(tmp, os.fspath(path))
        except BaseException:
            _remove_quiet(tmp)
            raise
    finally:
        _sigterm_guard.release(token)


def atomic_write_bytes(path, data) -> None:
    with atomic_open(path, "wb") as f:
        f.write(data)


class AtomicPublish:
    """Multi-file publish: `stage*()` writes EVERY new file to a tmp first (nothing at the
    real names changes), then `commit()` replaces them in the order staged. A failure at
    any point before the first replace (incl. any stage*() call) leaves the previous set
    byte-identical and no tmp behind (use as a context manager; leaving it on an exception
    aborts). RESIDUAL WINDOW: the replaces are individually atomic but not jointly -- a
    crash BETWEEN two os.replace calls (a few syscalls, no payload I/O) can leave a new
    file beside an old one. Stage payload first and metrics last, so metrics never
    describe an artifact that is not yet there. SIGTERM is turned into SystemExit from the
    first stage until commit()/abort() so a terminated run cleans its tmps."""

    def __init__(self):
        self._staged = []      # (tmp, final) in commit order
        self._removals = []    # paths deleted after all replaces succeeded
        self._guarded = False
        self._token = False

    def _guard(self) -> None:
        if not self._guarded:
            self._token = _sigterm_guard.acquire()
            self._guarded = True

    def _unguard(self) -> None:
        if self._guarded:
            self._guarded = False
            token, self._token = self._token, False
            _sigterm_guard.release(token)

    def __del__(self):
        # CONTRACT: AtomicPublish is WITH-ONLY (`with ply_io.AtomicPublish() as pub:`) or must
        # be commit()ed/abort()ed explicitly. A publish dropped without either is a misuse;
        # __del__ does best-effort removal of ITS OWN staged tmp files. It never takes the
        # guard lock, never touches _main_depth/_prev, never changes the signal disposition
        # (a finalizer can run at ANY bytecode, on ANY thread, inside the guard's locked
        # region: R48-01/02). A dropped publish that still holds a main-thread guard hold is
        # recorded in the lock-free `_orphans` list; the next main-thread acquire/release
        # reclaims the hold (R51-02). SIGTERM can never raise inside this finalizer: the guard
        # handler walks the stack, sees this frame and DEFERS (flag + delayed raw-thread
        # re-send, `_redeliver`; T45d), so there is nothing to catch here (T45e).
        try:
            if getattr(self, "_guarded", False) and getattr(self, "_token", False):
                _sigterm_guard._orphans.append(1)
                self._guarded = False
            for tmp, _ in list(getattr(self, "_staged", ())):
                try:
                    _remove_quiet(tmp)
                except BaseException:
                    pass
                _STAGING.discard(os.path.abspath(tmp))
                _SYNCED.discard(os.path.abspath(tmp))
        except BaseException:
            pass

    def _register(self, path) -> str:
        self._guard()
        tmp = _tmp_path_for(path)
        self._staged.append((tmp, os.fspath(path)))      # registered first: abort() cleans a half-write
        _STAGING.add(os.path.abspath(tmp))
        return tmp

    def stage_bytes(self, path, data) -> None:
        tmp = self._register(path)
        with open(tmp, "wb") as f:
            f.write(data)
            _fsync(f)

    def stage_with(self, path, writer) -> None:
        """writer(tmp_path) must write a complete file at the path it is given (e.g.
        write_asset_ply). atomic_open recognises the staged tmp and writes it in place (one
        tmp, one fsync); a writer that bypasses atomic_open is fsync'd here. Published to
        `path` only at commit()."""
        tmp = self._register(path)
        writer(tmp)
        if os.path.abspath(tmp) not in _SYNCED:
            with open(tmp, "rb+") as f:
                _fsync(f)

    def remove_on_commit(self, path) -> None:
        self._removals.append(os.fspath(path))

    def _forget(self) -> None:
        for tmp, _ in self._staged:
            _STAGING.discard(os.path.abspath(tmp))
            _SYNCED.discard(os.path.abspath(tmp))

    def abort(self) -> None:
        for tmp, _ in self._staged:
            _remove_quiet(tmp)
        self._forget()
        self._staged.clear()
        self._removals.clear()
        self._unguard()

    def commit(self) -> None:
        try:
            for tmp, final in self._staged:
                _replace(tmp, final)
        except BaseException:
            self.abort()
            raise
        self._forget()
        self._staged.clear()
        for p in self._removals:
            _remove_quiet(p)
        self._removals.clear()
        self._unguard()

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if et is not None:
            self.abort()
        return False


# --- extended asset: write ----------------------------------------------------
def write_asset_ply(path: str, g: AssetGaussians) -> None:
    layout = schema.field_layout(g.n_basis)  # [(name, "f4"|"u1"), ...]
    dt = np.dtype([(name, "<f4" if t == "f4" else "|u1") for name, t in layout])
    out = np.empty(g.count, dtype=dt)

    out["x"], out["y"], out["z"] = g.xyz[:, 0], g.xyz[:, 1], g.xyz[:, 2]
    out["scale_0"], out["scale_1"], out["scale_2"] = g.scale[:, 0], g.scale[:, 1], g.scale[:, 2]
    for i in range(4):
        out[f"rot_{i}"] = g.rot[:, i]
    out["opacity"] = g.opacity
    out["albedo_r"], out["albedo_g"], out["albedo_b"] = g.albedo[:, 0], g.albedo[:, 1], g.albedo[:, 2]
    out["nx"], out["ny"], out["nz"] = g.normal[:, 0], g.normal[:, 1], g.normal[:, 2]
    out["rough"] = g.rough
    out["trans"] = g.trans
    # v2 emission: default to zeros when the caller passes none (v1 callers). The
    # columns are always written, so every asset on disk is v2.
    emission = (np.zeros((g.count, 3), np.float32) if g.emission is None
                else np.asarray(g.emission, np.float32).reshape(g.count, 3))
    out["emission_r"], out["emission_g"], out["emission_b"] = (
        emission[:, 0], emission[:, 1], emission[:, 2])
    out["label"] = g.label.astype(np.uint8)
    for b in range(g.n_basis):
        out[f"b{b}_r"] = g.basis[:, b, 0]
        out[f"b{b}_g"] = g.basis[:, b, 1]
        out[f"b{b}_b"] = g.basis[:, b, 2]

    header = ["ply", "format binary_little_endian 1.0", f"comment {schema.HEADER_COMMENT}",
              f"element vertex {g.count}"]
    for name, t in layout:
        header.append(f"property {_ply_prop_name(t)} {name}")
    header.append("end_header\n")
    with atomic_open(path) as f:
        f.write(("\n".join(header)).encode("ascii"))
        f.write(out.tobytes(order="C"))


# --- extended asset: read -----------------------------------------------------
def read_asset_ply(path: str, *, strict_label_range: bool = False) -> AssetGaussians:
    """Read an extended asset PLY. `label` must be PLY uchar and the emission triple
    all-or-none (always enforced, mirrors the Godot importer). `strict_label_range=True`
    also refuses a label > max(schema.LABELS); it defaults OFF because the transmission
    stage owns its own out-of-schema gate (SystemExit "out-of-schema", pinned by
    test_transmission) and must still see such labels to report it. T70 open question."""
    arr, names, comments = _read_structured(path)
    # provenance gate: this must be one of OUR extended assets, at OUR schema
    # version. A foreign / version-mismatched PLY must fail loudly, not load
    # silently with the wrong field semantics.
    ver = _schema_version_from_comments(comments)
    if ver is None:
        raise ValueError(
            f"{path}: not a splat_relight asset PLY "
            f"(missing '{schema.HEADER_COMMENT}' header comment)")
    # Back-compat: accept every supported version (v1 has no emission columns; v2 does).
    # An unknown version still fails loudly rather than loading with wrong field semantics.
    if ver not in schema.SUPPORTED_READ_VERSIONS:
        raise ValueError(
            f"{path}: schema version mismatch — file is v{ver}, this code reads "
            f"v{sorted(schema.SUPPORTED_READ_VERSIONS)}")
    n_basis = sum(1 for nm in names if nm.startswith("b") and nm.endswith("_r") and nm[1:-2].isdigit())
    def col(*ns):
        return np.stack([arr[n] for n in ns], axis=-1).astype(np.float32)
    # OPTIONAL emission columns (mirror the decompose `label` optional-column pattern):
    # present in v2 files, absent in v1 -> default to zeros so v1 assets still load.
    _EMISSION_COLS = ("emission_r", "emission_g", "emission_b")
    # All-or-none (mirrors relight_ply_loader.gd): a PARTIAL triple is refused, never zero-filled.
    _present = [c for c in _EMISSION_COLS if c in names]
    if len(_present) == 3:
        emission = col(*_EMISSION_COLS)
    elif not _present:
        emission = np.zeros((int(arr.shape[0]), 3), np.float32)
    else:
        _missing = [c for c in _EMISSION_COLS if c not in names]
        raise ValueError(
            f"{path}: partial emission columns, missing '{_missing[0]}' "
            f"(emission_r/g/b are all-or-none)")
    # `label` must be a PLY uchar (u8) and within the schema enum (mirrors the Godot importer):
    # a float/int label was silently wrapped by .astype(uint8) (300.7 -> 44).
    if arr.dtype["label"] != np.dtype("u1"):
        raise ValueError(
            f"{path}: property 'label' has PLY dtype {arr.dtype['label'].str!r}, expected uchar (uint8)")
    if strict_label_range and arr.shape[0] and int(arr["label"].max()) > max(schema.LABELS):
        raise ValueError(
            f"{path}: property 'label' out of range: max {int(arr['label'].max())} "
            f"> {max(schema.LABELS)} (schema.LABELS)")
    basis = None
    if n_basis:
        basis = np.stack(
            [np.stack([arr[f"b{b}_r"], arr[f"b{b}_g"], arr[f"b{b}_b"]], axis=-1) for b in range(n_basis)],
            axis=1,
        ).astype(np.float32)
    return AssetGaussians(
        xyz=col("x", "y", "z"),
        scale=col("scale_0", "scale_1", "scale_2"),
        rot=col("rot_0", "rot_1", "rot_2", "rot_3"),
        opacity=arr["opacity"].astype(np.float32),
        albedo=col("albedo_r", "albedo_g", "albedo_b"),
        normal=col("nx", "ny", "nz"),
        rough=arr["rough"].astype(np.float32),
        trans=arr["trans"].astype(np.float32),
        label=arr["label"].astype(np.uint8),
        basis=basis,
        emission=emission,
    )


# --- vanilla 3DGS: read -------------------------------------------------------
def read_standard_3dgs_ply(path: str) -> dict:
    """Read a vanilla 3DGS PLY. Returns dict of numpy arrays:
    xyz (N,3), f_dc (N,3), f_rest (N,K) [K=0 if absent], opacity (N,),
    scale (N,3), rot (N,4 wxyz)."""
    arr, names, _comments = _read_structured(path)
    nameset = set(names)

    # Validate the full required field set BEFORE accessing any column — otherwise
    # a missing field surfaces as a bare KeyError from `need(...)` and the helpful
    # ValueError below is unreachable.
    required = {"x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
                "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"}
    missing = required - nameset
    if missing:
        raise ValueError(f"not a standard 3DGS PLY, missing {sorted(missing)}")

    def need(*ns):
        return np.stack([arr[n] for n in ns], axis=-1).astype(np.float32)

    f_rest_names = sorted([n for n in names if n.startswith("f_rest_")],
                          key=lambda s: int(s.split("_")[-1]))
    return {
        "xyz": need("x", "y", "z"),
        "f_dc": need("f_dc_0", "f_dc_1", "f_dc_2"),
        "f_rest": (np.stack([arr[n] for n in f_rest_names], axis=-1).astype(np.float32)
                   if f_rest_names else np.zeros((arr.shape[0], 0), np.float32)),
        "opacity": arr["opacity"].astype(np.float32),
        "scale": need("scale_0", "scale_1", "scale_2"),
        "rot": need("rot_0", "rot_1", "rot_2", "rot_3"),
    }


# --- vanilla 3DGS: write ------------------------------------------------------
def write_standard_3dgs_ply(path, xyz, sh0, shN, opacity, scales, quats):
    """Write a vanilla 3DGS PLY readable by GDGS and other tools.

    Layout: x,y,z, f_dc_0..2, f_rest_0..(3*Krest-1), opacity, scale_0..2, rot_0..3.
    Uses the ORIGINAL-3DGS channel-major f_rest ordering (all R coeffs, then G,
    then B). Inputs (numpy):
      xyz (N,3); sh0 (N,1,3) or (N,3); shN (N,Krest,3) [may be empty];
      opacity (N,) [logit]; scales (N,3) [log]; quats (N,4) [w,x,y,z].
    """
    xyz = np.asarray(xyz, np.float32).reshape(-1, 3)
    n = xyz.shape[0]
    sh0 = np.asarray(sh0, np.float32).reshape(n, 3)
    shN = np.asarray(shN, np.float32).reshape(n, -1, 3) if np.size(shN) else np.zeros((n, 0, 3), np.float32)
    krest = shN.shape[1]
    opacity = np.asarray(opacity, np.float32).reshape(n)
    scales = np.asarray(scales, np.float32).reshape(n, 3)
    quats = np.asarray(quats, np.float32).reshape(n, 4)
    qprob = quat_problems(quats)           # zero-norm/NaN/Inf would silently become NaN below
    if qprob:
        raise ValueError("write_standard_3dgs_ply refused: " + "; ".join(qprob))
    quats = quats / np.linalg.norm(quats, axis=1, keepdims=True)

    names = ["x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2"]
    names += [f"f_rest_{i}" for i in range(3 * krest)]
    names += ["opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
    dt = np.dtype([(nm, "<f4") for nm in names])
    out = np.empty(n, dt)
    out["x"], out["y"], out["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    out["f_dc_0"], out["f_dc_1"], out["f_dc_2"] = sh0[:, 0], sh0[:, 1], sh0[:, 2]
    for c in range(3):                    # channel-major: R(0..K-1), G, B
        for k in range(krest):
            out[f"f_rest_{c * krest + k}"] = shN[:, k, c]
    out["opacity"] = opacity
    out["scale_0"], out["scale_1"], out["scale_2"] = scales[:, 0], scales[:, 1], scales[:, 2]
    for i in range(4):
        out[f"rot_{i}"] = quats[:, i]

    header = ["ply", "format binary_little_endian 1.0", f"element vertex {n}"]
    header += [f"property float {nm}" for nm in names] + ["end_header\n"]
    with atomic_open(path) as f:
        f.write("\n".join(header).encode("ascii"))
        f.write(out.tobytes(order="C"))


# --- decompose intermediate: write / read ------------------------------------
# The decompose stage emits a standard-3DGS PLY (geometry PRE-flip, so it stays a
# valid vanilla 3DGS file) PLUS the per-Gaussian material attributes it solved for
# (albedo/normal/rough), which `export` consumes instead of its M1 placeholders.
# This is an INTERMEDIATE pipeline artifact, NOT the shipped asset schema: it does
# NOT bump SCHEMA_VERSION and does NOT touch the Godot importer (the built asset.ply
# still comes only from write_asset_ply). It lives here because ALL PLY byte I/O
# must (CLAUDE.md invariant). Extra columns are appended after the standard fields.
_DECOMPOSE_EXTRA = ["albedo_r", "albedo_g", "albedo_b", "nx", "ny", "nz", "rough"]
# OPTIONAL per-Gaussian material label (u8), appended by the `label` stage AFTER
# decompose. It is optional so that a fresh decompose output (no label column) still
# reads/writes byte-identically to before, and the two other write_decompose_ply call
# sites (tests) that pass no label are unaffected. Semantics per schema.LABELS. This is
# still the decompose INTERMEDIATE, not the shipped asset schema — no SCHEMA_VERSION bump.
_DECOMPOSE_LABEL = "label"


def write_decompose_ply(path, xyz, sh0, opacity, scales, quats, albedo, normal, rough,
                        label=None):
    """Write the decompose intermediate: standard 3DGS geometry (no f_rest) + the
    solved albedo_r/g/b, nx/ny/nz, rough columns. All arrays PRE-flip (COLMAP frame).
      xyz (N,3); sh0 (N,3) [SH DC carried from train_base]; opacity (N,) [logit];
      scales (N,3) [log]; quats (N,4) [w,x,y,z]; albedo (N,3); normal (N,3) [unit];
      rough (N,).
      label (N,) u8 OPTIONAL — the `label` stage appends it; omit (None) to write the
      pre-label decompose output byte-identically to before (no label column emitted)."""
    xyz = np.asarray(xyz, np.float32).reshape(-1, 3)
    n = xyz.shape[0]
    sh0 = np.asarray(sh0, np.float32).reshape(n, 3)
    opacity = np.asarray(opacity, np.float32).reshape(n)
    scales = np.asarray(scales, np.float32).reshape(n, 3)
    quats = np.asarray(quats, np.float32).reshape(n, 4)
    qprob = quat_problems(quats)           # same gate as write_standard_3dgs_ply (R89 MINOR-3)
    if qprob:
        raise ValueError("write_decompose_ply refused: " + "; ".join(qprob))
    quats = quats / np.linalg.norm(quats, axis=1, keepdims=True)
    albedo = np.asarray(albedo, np.float32).reshape(n, 3)
    normal = np.asarray(normal, np.float32).reshape(n, 3)
    rough = np.asarray(rough, np.float32).reshape(n)
    has_label = label is not None
    if has_label:
        label = np.asarray(label, np.uint8).reshape(n)

    names = ["x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2",
             "opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
    names += _DECOMPOSE_EXTRA
    # dtype is f4 for every column EXCEPT the optional u1 label appended last.
    dt = np.dtype([(nm, "<f4") for nm in names]
                  + ([(_DECOMPOSE_LABEL, "|u1")] if has_label else []))
    out = np.empty(n, dt)
    out["x"], out["y"], out["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    out["f_dc_0"], out["f_dc_1"], out["f_dc_2"] = sh0[:, 0], sh0[:, 1], sh0[:, 2]
    out["opacity"] = opacity
    out["scale_0"], out["scale_1"], out["scale_2"] = scales[:, 0], scales[:, 1], scales[:, 2]
    for i in range(4):
        out[f"rot_{i}"] = quats[:, i]
    out["albedo_r"], out["albedo_g"], out["albedo_b"] = albedo[:, 0], albedo[:, 1], albedo[:, 2]
    out["nx"], out["ny"], out["nz"] = normal[:, 0], normal[:, 1], normal[:, 2]
    out["rough"] = rough
    if has_label:
        out[_DECOMPOSE_LABEL] = label

    header = ["ply", "format binary_little_endian 1.0", "comment splat_relight_decompose 1",
              f"element vertex {n}"]
    header += [f"property float {nm}" for nm in names]
    if has_label:
        header += [f"property uchar {_DECOMPOSE_LABEL}"]
    header += ["end_header\n"]
    with atomic_open(path) as f:
        f.write("\n".join(header).encode("ascii"))
        f.write(out.tobytes(order="C"))


def read_decompose_ply(path: str) -> dict:
    """Read the decompose intermediate. Returns read_standard_3dgs_ply's dict PLUS
    'albedo' (N,3), 'normal' (N,3), 'rough' (N,), and — ONLY if the file carries it —
    'label' (N,) u8. Raises if the material columns are absent (i.e. the file is a plain
    3DGS PLY, not a decompose output). The 'label' key is absent (not None) when no label
    stage has run, so callers `("label" in dict)` to distinguish real labels from none."""
    base = read_standard_3dgs_ply(path)
    arr, names, _comments = _read_structured(path)
    missing = set(_DECOMPOSE_EXTRA) - set(names)
    if missing:
        raise ValueError(f"{path}: not a decompose PLY, missing {sorted(missing)}")
    base["albedo"] = np.stack([arr["albedo_r"], arr["albedo_g"], arr["albedo_b"]], -1).astype(np.float32)
    base["normal"] = np.stack([arr["nx"], arr["ny"], arr["nz"]], -1).astype(np.float32)
    base["rough"] = arr["rough"].astype(np.float32)
    if _DECOMPOSE_LABEL in names:
        # same uchar check as read_asset_ply (R78): a float/int label wraps via .astype(uint8)
        # (300.7 -> 44) and used to launder through export as a real label
        if arr.dtype[_DECOMPOSE_LABEL] != np.dtype("u1"):
            raise ValueError(
                f"{path}: property 'label' has PLY dtype {arr.dtype[_DECOMPOSE_LABEL].str!r}, "
                f"expected uchar (uint8)")
        base["label"] = arr[_DECOMPOSE_LABEL].astype(np.uint8)
    return base
