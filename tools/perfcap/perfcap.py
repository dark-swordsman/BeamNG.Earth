#!/usr/bin/env python3
"""Standard performance capture: one run = one folder with the same files and the same summary, so runs before and
after a change compare line by line (perfcap.py compare). Runs on the machine with the game and the server (Linux:
reads /proc).

    perfcap.py record --out RUNS/<label> [--seconds N] [--cache cold|warm|-] [--note TEXT] [--teleport LAT,LON
                      [--settle S]] [-- DRIVE.PY ARGS...]
    perfcap.py replay --rec REC.in.zst --out RUNS/<label> [--fast | --speed X] [--cache ...] [--note ...]
                                              a recorded session against the running server, no game (hostreplay)
    perfcap.py summary RUNS/<label>           (re)write summary.json / summary.md from the raw files
    perfcap.py compare RUNS/a RUNS/b ...      the summaries side by side

record: with drive.py arguments after "--" the capture lasts for that drive (tools/drive.py, its own output in
<out>/drive/); else --seconds (default 60). The game's MCP server must be on (tools/mcp.py), the server running.

Files in a run folder:
  manifest.json   what ran: label, note, cache state, git commit / branch / dirty of this checkout, the server's command
                  line (its --cache-dir), machine (CPU, RAM, GPU), game version, the game's fps limit, Python
  game/bins.csv   the game's frames in BIN_MS bins (tools/perfcap/perfcap.lua): frames, mean / max ms, over 33/50/100,
                  engine CPU ms, GPU wait, Lua heap MB, speed, z, each mod part's ms (sum in the bin) and max
  game/frames.txt each frame's wall ms (harness frames left out)
  game/spikes.json frames over SPIKE_MS with the mod's parts and the engine's phases
  game/moving.txt the frames of frames.txt in which the game wasn't paused (the mod's holds): summary frames_moving
  game/hitches.json the mod's own hitch records (frames over 50 ms), the ground operations, the engine's phases a frame
  procs.jsonl     every PROC_S: per role (game, earthd, bnge:<pool>, py:<comm>) processes, CPU % of one core, RSS MB;
                  every PSS_S also PSS and swap MB (smaps_rollup); MemAvailable, swap used
  server.log      the server log's lines written during the run
  events.jsonl    lines of server.log matching EVENTS (load boosts, memory, recycles, warnings / errors)
  summary.json, summary.md   the standard numbers (summarize)
"""
import argparse
import json
import os
import platform
import re
import shutil
import statistics as st
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "tools"))
import mcp  # noqa: E402

BIN_MS = 100
SPIKE_MS = 50
PROC_S = 0.2
PSS_S = 1.0
SERVER_LOG = os.path.expanduser("~/.cache/beamng-earth/logs/server.log")
EVENTS = [
    ("boost", re.compile(r"(load|catch-up) boost (on|off)|more cores")),
    ("memory", re.compile(r"earthd\.memwatch|memory: |\bshed\b|rotat")),
    ("recycle", re.compile(r"recycl|hung|died|respawn")),
    ("anchor", re.compile(r"earthd: anchor \d+ \(.*\) ready in|rebase", re.I)),
    ("warning", re.compile(r" WARNING ")),
    ("error", re.compile(r" ERROR |Traceback")),
]
TICK = os.sysconf("SC_CLK_TCK")
PAGE_MB = os.sysconf("SC_PAGE_SIZE") / 2**20


# ---------------------------------------------------------------------------------------------- the processes
def _read(p):
    try:
        with open(p, "rb") as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return None


class ProcSampler(threading.Thread):
    """Per-role CPU and memory of the game and the server's processes (roles as in the module doc)."""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.path, self.stop_ev, self.roles, self.last = path, threading.Event(), {}, {}
        self.server_cpu = []        # (t, server CPU %): the replay's --drain watches it for idle

    def role(self, pid, comm, ppid, table):
        if comm.startswith("bnge:"):        # (named by the pool after it starts: read every sample, never cached)
            return comm
        if (pid, comm) in self.roles:
            return self.roles[(pid, comm)]
        cmd = (_read(f"/proc/{pid}/cmdline") or "").replace("\0", " ")
        r = None
        if "BeamNG.drive.x64" in cmd or comm.startswith("BeamNG.drive"):
            r = "game"
        elif "earthd.py" in cmd:
            r = "earthd"
        elif comm.startswith("bnge:"):
            r = comm
        else:
            q = ppid
            for _ in range(10):
                if q not in table:
                    break
                if table[q][2] == "earthd":
                    r = "py:" + comm
                    break
                q = table[q][1]
        self.roles[(pid, comm)] = r
        return r

    def run(self):
        t0, next_pss = time.monotonic(), 0.0
        with open(self.path, "w") as f:
            while not self.stop_ev.is_set():
                now = time.monotonic()
                table = {}
                for d in os.listdir("/proc"):
                    if not d.isdigit():
                        continue
                    s = _read(f"/proc/{d}/stat")
                    if not s:
                        continue
                    i = s.rfind(")")
                    comm, fl = s[s.find("(") + 1:i], s[i + 2:].split()
                    pid = int(d)
                    table[pid] = [comm, int(fl[1]), None, int(fl[11]) + int(fl[12]), int(fl[21])]
                for pid in sorted(table):
                    table[pid][2] = self.role(pid, table[pid][0], table[pid][1], table)
                pss = now >= next_pss
                if pss:
                    next_pss = now + PSS_S
                roles = {}
                for pid, (comm, ppid, role, cpu, _rss) in table.items():
                    if not role:
                        continue
                    a = roles.setdefault(role, {"n": 0, "cpu": 0.0, "rss": 0})
                    a["n"] += 1
                    prev = self.last.get(pid)
                    if prev:
                        a["cpu"] += 100.0 * (cpu - prev[1]) / TICK / max(1e-3, now - prev[0])
                    self.last[pid] = (now, cpu)
                    m = (_read(f"/proc/{pid}/statm") or "0 0").split()
                    a["rss"] += int(int(m[1]) * PAGE_MB)
                    if pss:
                        for line in (_read(f"/proc/{pid}/smaps_rollup") or "").splitlines():
                            k, _, v = line.partition(":")
                            if k in ("Pss", "Swap"):
                                a[k.lower()] = a.get(k.lower(), 0) + int(v.split()[0]) // 1024
                for a in roles.values():
                    a["cpu"] = round(a["cpu"], 1)
                self.server_cpu.append((now - t0, sum(v["cpu"] for k, v in roles.items() if k != "game")))
                mi = {}
                for line in (_read("/proc/meminfo") or "").splitlines():
                    k, _, v = line.partition(":")
                    if k in ("MemAvailable", "SwapTotal", "SwapFree"):
                        mi[k] = int(v.split()[0]) // 1024
                f.write(json.dumps({"t": round(now - t0, 2), "availMB": mi.get("MemAvailable"),
                                    "swapMB": mi.get("SwapTotal", 0) - mi.get("SwapFree", 0), "roles": roles}) + "\n")
                self.stop_ev.wait(max(0.0, PROC_S - (time.monotonic() - now)))


# ---------------------------------------------------------------------------------------------- the manifest
def _sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10, cwd=REPO).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def user_dir():
    try:
        return json.load(open(os.path.join(REPO, ".beamng_earth.json")))["user_dir"]
    except (OSError, ValueError, KeyError):
        return os.path.expanduser("~/.local/share/BeamNG/BeamNG.drive/current")


def manifest(a):
    m = {"label": os.path.basename(os.path.abspath(a.out)), "note": a.note, "cache": a.cache,
         "started": time.strftime("%Y-%m-%d %H:%M:%S"), "drive": a.drive or None, "seconds": a.seconds,
         "bin_ms": BIN_MS, "spike_ms": SPIKE_MS, "proc_s": PROC_S}
    m["git"] = {"commit": _sh(["git", "rev-parse", "--short=9", "HEAD"]),
                "branch": _sh(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
                "dirty": bool(_sh(["git", "status", "--porcelain", "--untracked-files=no"]))}
    srv = _sh(["pgrep", "-af", "earthd.py"])
    m["server_cmd"] = srv.splitlines()[0].split(" ", 1)[-1] if srv else None
    cpu = next((ln.split(":", 1)[1].strip() for ln in (_read("/proc/cpuinfo") or "").splitlines()
                if ln.startswith("model name")), None)
    mem = next((int(ln.split()[1]) // 1024 for ln in (_read("/proc/meminfo") or "").splitlines()
                if ln.startswith("MemTotal")), None)
    m["machine"] = {"cpu": cpu, "threads": os.cpu_count(), "ramMB": mem, "kernel": platform.release(),
                    "gpu": _sh(["nvidia-smi", "--query-gpu=name,power.limit", "--format=csv,noheader"]) or None,
                    "python": platform.python_version()}
    ud = user_dir()
    try:
        s = json.load(open(os.path.join(ud, "settings", "settings.json")))
        m["game_settings"] = {k: s.get(k) for k in ("fpsLimitEnabled", "fpsLimit", "vsync", "GraphicDisplayModes",
                                                    "GraphicDisplayResolutions") if k in s}
    except (OSError, ValueError):
        m["game_settings"] = None
    log = _read(os.path.join(ud, "beamng.log")) or ""
    v = re.search(r"Saving version '([0-9.]+)'", log)
    m["game_version"] = v.group(1) if v else None
    return m


PATCHES = ("gcpatch", "texkeep", "terfast", "dtsmooth", "cloudctl")


def engine_patches():
    """The preload library's state in the running game (tools/gcpatch): is it mapped there, and each patch's status line,
    None for one written before this game started (Linux)."""
    since = mapped = None
    for pid in _sh(["pgrep", "-f", "BeamNG.drive.x64"]).split():
        try:            # (not the runtime's wrappers, nor the interface's helper processes: --type=...)
            if os.path.basename(os.readlink(f"/proc/{pid}/exe")) != "BeamNG.drive.x64" \
                    or "--type=" in (_read(f"/proc/{pid}/cmdline") or ""):
                continue
            ticks = int((_read(f"/proc/{pid}/stat") or "").rsplit(")", 1)[1].split()[19])
            boot = int(re.search(r"^btime (\d+)", _read("/proc/stat") or "", re.M)[1])
        except (OSError, IndexError, ValueError, TypeError):
            continue
        since = boot + ticks / os.sysconf("SC_CLK_TCK")
        mapped = "libbngearth_gcpatch.so" in (_read(f"/proc/{pid}/maps") or "")
        break
    if since is None:
        return None
    lines = {}
    for name in PATCHES:
        text = (_read(os.path.join(user_dir(), "temp", f"beamngEarth_{name}.txt")) or "").strip()
        when = text.split(" ", 1)[0]
        lines[name] = text if when.isdigit() and int(when) >= since - 3 else None
    return {"mapped": mapped, "status": lines}


REBUILD_LINE = re.compile(r"Physics collision reloaded in ([0-9.]+)s \((\d+) instances generated in ([0-9.]+)s, "
                          r"using\s+([0-9.]+)mb\)")


def rebuild_lines(path, pos):
    """The engine's own line for each collision rebuild since byte pos of the game's log: [s, instances, MB]."""
    try:
        with open(path, "rb") as f:
            f.seek(pos if os.path.getsize(path) >= pos else 0)
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [[float(m[1]), int(m[2]), float(m[4])] for m in REBUILD_LINE.finditer(text)]


def rebuild_stats(R, engine, H, mins, skip_s):
    """Collision rebuilds: how many a minute, by cause (rebuildlog.lua on, else by why), those in a frame over 50 ms."""
    rows = [r for r in R.get("rebuilds") or [] if r["t"] >= skip_s]
    slow = {}
    for h in H.get("hitches") or []:
        if not (h.get("paused") or h.get("harness")):
            slow[h["f"]] = max(h["ms"], slow.get(h["f"], 0))
    causes, used = {}, set()
    for r in rows:
        c = causes.setdefault(r["e"].get("cause") or r["e"].get("why") or "?", {"n": 0, "avoidable": 0, "over50": 0, "lost_ms": 0.0})
        c["n"] += 1
        c["avoidable"] += 1 if r["e"].get("avoidable") else 0
        # (the rebuild's frame or one of the two after it, each slow frame counted once)
        f = next((f for f in range(r["f"], r["f"] + 3) if f in slow and f not in used), None)
        if f is not None:
            used.add(f)
            c["over50"] += 1
            c["lost_ms"] = r1(c["lost_ms"] + slow[f] - 50)
    out = {"n": len(rows), "per_min": r1(len(rows) / mins), "causes": causes, "log_on": R.get("logOn"), "parts": R.get("parts"),
           "refresh_on": R.get("refreshOn"), "refresh": R.get("refresh"), "ahead_lead_s": R.get("aheadLeadS"),
           "keep_same": R.get("keepSame"), "skins_kept": R.get("skinsKept")}
    if engine:
        out["engine"] = {"n": len(engine), "mean_ms": r1(st.mean(e[0] for e in engine) * 1000),
                         "max_ms": r1(max(e[0] for e in engine) * 1000), "mean_mb": r1(st.mean(e[2] for e in engine))}
    return out


# ---------------------------------------------------------------------------------------------- record
def lua(code):
    return mcp.lua(code)


def record(a):
    out = os.path.abspath(a.out)
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit(f"{out} exists and is not empty")
    os.makedirs(os.path.join(out, "game"), exist_ok=True)
    m = manifest(a)
    json.dump(m, open(os.path.join(out, "manifest.json"), "w"), indent=1)
    log_pos = os.path.getsize(SERVER_LOG) if os.path.exists(SERVER_LOG) else 0
    if a.teleport:
        lat, lon = (float(x) for x in a.teleport.split(","))
        print("teleport:", lua(f"local api = rawget(_G, 'beamngEarth_api') return tostring(api.teleport({lat}, {lon}))"))
        t_tp = time.time()
        time.sleep(5)
        while time.time() - t_tp < 600:
            if lua("local a = rawget(_G, 'beamngEarth_api') return tostring(a.ready())").strip() == "true":
                break
            time.sleep(2)
        m["teleport"] = {"to": [lat, lon], "ready_s": round(time.time() - t_tp, 1), "settle_s": a.settle}
        print(f"ready {m['teleport']['ready_s']} s after the teleport; settling {a.settle:g} s")
        time.sleep(a.settle)
        log_pos = os.path.getsize(SERVER_LOG) if os.path.exists(SERVER_LOG) else 0
    rec = open(os.path.join(HERE, "perfcap.lua")).read()
    print(lua(rec))
    game_log = os.path.join(user_dir(), "beamng.log")
    game_log_pos = os.path.getsize(game_log) if os.path.exists(game_log) else 0
    ps = ProcSampler(os.path.join(out, "procs.jsonl"))
    ps.start()
    print(lua(f"return PCAP.start({{ bin = {BIN_MS}, spike = {SPIKE_MS} }})"))
    t0 = time.time()
    rc = None
    try:
        if a.drive:
            cmd = [sys.executable, os.path.join(REPO, "tools", "drive.py"), "--out", os.path.join(out, "drive")] + a.drive
            print("drive:", " ".join(cmd[2:]))
            rc = subprocess.run(cmd, cwd=REPO).returncode
        else:
            time.sleep(a.seconds)
    except KeyboardInterrupt:
        print("stopped early")
    finally:
        wall = time.time() - t0
        print(lua("return PCAP.stop()"))
        ps.stop_ev.set()
        ps.join(5)
        vfs = f"/temp/perfcap/{m['label']}"
        print(lua(f"return PCAP.dump('{vfs}')"))
        src = os.path.join(user_dir(), vfs.lstrip("/"))
        m["engine_patches"] = engine_patches()
        rb = rebuild_lines(os.path.join(user_dir(), "beamng.log"), game_log_pos)
        with open(os.path.join(out, "game", "engine_rebuilds.json"), "w") as f:
            json.dump(rb, f)
        for fn in ("bins.csv", "spikes.json", "frames.txt", "moving.txt", "hitches.json", "rebuilds.json"):
            if os.path.exists(os.path.join(src, fn)):
                shutil.move(os.path.join(src, fn), os.path.join(out, "game", fn))
        if os.path.exists(SERVER_LOG):
            with open(SERVER_LOG, "rb") as f:
                f.seek(log_pos if os.path.getsize(SERVER_LOG) >= log_pos else 0)
                open(os.path.join(out, "server.log"), "wb").write(f.read())
        m.update(wall_s=round(wall, 1), drive_exit=rc)
        json.dump(m, open(os.path.join(out, "manifest.json"), "w"), indent=1)
    summarize(out)
    print(open(os.path.join(out, "summary.md")).read())


DRAIN_IDLE_PCT = 25.0     # --drain: the server counts as idle when its CPU stays under this (% of one core) ...
DRAIN_WINDOW_S = 15.0     # ... over this many seconds


def drain_wait(proc, ps, t0, a):
    """--drain: the frames stop at the cut but the connection stays; wait until the server is idle (all it was asked
    for built), then stop the replay. Returns when it went idle (s since the start) or that it hit --drain-max."""
    cut_t = a.seconds / (1.0 if a.fast else a.speed) if not a.fast else 0.0
    while proc.poll() is None:
        time.sleep(1.0)
        t = time.time() - t0
        if t < cut_t + DRAIN_WINDOW_S:
            continue
        win = [c for (ts, c) in ps.server_cpu if ts >= t - DRAIN_WINDOW_S]
        if win and max(win) < DRAIN_IDLE_PCT * 2 and sum(win) / len(win) < DRAIN_IDLE_PCT:
            idle = round(t - DRAIN_WINDOW_S, 1)
            print(f"server idle from {idle:g} s (cut at {cut_t:g} s): drained in {idle - cut_t:.1f} s")
            proc.terminate()
            proc.wait(10)
            return {"idle_at_s": idle, "drain_s": round(idle - cut_t, 1), "hit_max": False}
        if t > cut_t + a.drain_max:
            break
    if proc.poll() is None:
        proc.terminate()
        proc.wait(10)
    print("drain: never idle (hit --drain-max)")
    return {"idle_at_s": None, "drain_s": None, "hit_max": True}


def replay(a):
    """A recorded session (BNGE_HOST_RECORD) played again against the running server, no game: the processes sampled,
    the server log kept, the same summary (no game/ files: those rows stay empty)."""
    out = os.path.abspath(a.out)
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit(f"{out} exists and is not empty")
    os.makedirs(out, exist_ok=True)
    a.drive = None
    m = manifest(a)
    m.update(mode="replay", recording=os.path.abspath(a.rec), speed="fast" if a.fast else a.speed, cut_s=a.seconds)
    json.dump(m, open(os.path.join(out, "manifest.json"), "w"), indent=1)
    log_pos = os.path.getsize(SERVER_LOG) if os.path.exists(SERVER_LOG) else 0
    ps = ProcSampler(os.path.join(out, "procs.jsonl"))
    ps.start()
    t0 = time.time()
    cmd = [sys.executable, os.path.join(REPO, "tools", "hostreplay.py"), a.rec, str(a.port), os.path.join(out, "replay.jsonl"),
           "--linger", str(a.linger)] + (["--fast"] if a.fast else ["--speed", str(a.speed)])
    if a.drain:
        if a.seconds is None:
            raise SystemExit("--drain needs --seconds (the cut)")
        cmd[cmd.index("--linger") + 1] = str(a.drain_max)
        cmd += ["--cut", str(a.seconds)]
    print("replay:", " ".join(cmd[2:]))
    try:
        proc = subprocess.Popen(cmd, cwd=REPO)
        if a.drain:
            rc = drain_wait(proc, ps, t0, a)
            m.update(drain=dict(cut_s=a.seconds, idle_pct=DRAIN_IDLE_PCT, window_s=DRAIN_WINDOW_S, **rc))
            rc = proc.returncode
        else:
            try:
                rc = proc.wait(timeout=a.seconds)
            except subprocess.TimeoutExpired:
                proc.terminate()
                rc = proc.wait(10)
                print(f"replay cut at {a.seconds:g} s")
    finally:
        ps.stop_ev.set()
        ps.join(5)
        if os.path.exists(SERVER_LOG):
            with open(SERVER_LOG, "rb") as f:
                f.seek(log_pos if os.path.getsize(SERVER_LOG) >= log_pos else 0)
                open(os.path.join(out, "server.log"), "wb").write(f.read())
        m.update(wall_s=round(time.time() - t0, 1), replay_exit=rc if "rc" in locals() else None)
        json.dump(m, open(os.path.join(out, "manifest.json"), "w"), indent=1)
    summarize(out)
    print(open(os.path.join(out, "summary.md")).read())


# ---------------------------------------------------------------------------------------------- summary
def q(a, p):
    if not a:
        return None
    s = sorted(a)
    return s[min(len(s) - 1, int(p * len(s)))]


def r1(x):
    return None if x is None else round(x, 1)


CHECKPOINTS = (60, 120, 180, 300, 450)     # s: server PSS at these times (short replays compare here)
SKIP_S = 15.0       # frames_after_start: the first SKIP_S s left out (harness start: the test car spawned, the world arriving)


def frame_stats(ft):
    mins = max(1e-9, sum(ft) / 60000.0)
    return {"n": len(ft), "fps": r1(len(ft) / (sum(ft) / 1000.0)) if ft else None,
            "p50": r1(q(ft, .5)), "p95": r1(q(ft, .95)), "p99": r1(q(ft, .99)), "p999": r1(q(ft, .999)),
            "max": r1(max(ft) if ft else None),
            "over33_min": r1(sum(x > 33.4 for x in ft) / mins), "over50_min": r1(sum(x > 50 for x in ft) / mins),
            "over100_min": r1(sum(x > 100 for x in ft) / mins)}


# The mod's hitch parts and engine phases -> one cause a hitch. A block swap or a photo change also redraws the shadows
# and rebuilds the materials in the same frame, so an operation of the frame names it before the phases do.
OP_CAUSE = {"setBase": "ground photo", "swap": "block swap", "load": "block swap", "reswap": "block swap"}


def hitch_cause(h, ops):
    near = [o["op"] for o in ops if h["f"] - 2 <= o["f"] <= h["f"]]
    for op, name in OP_CAUSE.items():
        if op in near:
            return name
    eng, mod = h.get("engine") or {}, h.get("mod") or {}
    k = max(eng, key=eng.get) if isinstance(eng, dict) and eng else None
    if k is None or eng[k] < 0.35 * h["ms"]:
        return "unmeasured"
    if k != "Lua":
        return "engine " + k
    if isinstance(mod, dict) and mod and max(mod.values()) >= 0.4 * eng["Lua"]:
        part = max(mod, key=mod.get)
        return "message " + h["msg"] if part == "net" and h.get("msg") else "mod " + part
    return "Lua outside the mod"


def hitch_stats(H, skip_s=SKIP_S):
    """Hitches while driving (not paused, not a harness frame, after the start), by cause."""
    ops = [o for o in (H.get("ops") or [])]
    mins = max(1e-9, (H.get("movingMs") or 0) / 60000.0)
    by = {}
    for h in H.get("hitches") or []:
        if h.get("paused") or h.get("harness") or h["t"] < skip_s:
            continue
        by.setdefault(hitch_cause(h, ops), []).append(h["ms"])
    n = max(1, H.get("phaseFrames") or 0)
    opn = {}
    for o in ops:
        opn.setdefault(o["op"], []).append(o.get("ms"))
    return {"moving_s": r1(mins * 60), "paused_s": r1((H.get("pausedMs") or 0) / 1000.0),
            "self_ms_per_frame": round((H.get("selfMs") or 0) / max(1, H.get("frames") or 1), 3),
            "per_min": r1(sum(map(len, by.values())) / mins),
            # whole frames (update to update: a frame's Lua and its own drawing). frames_moving is timed from one
            # onPreRender to the next, which cuts such a spike in two: judge spikes by these
            "over100_min": r1(sum(x > 100 for v in by.values() for x in v) / mins),
            "lost_ms_min": r1(sum(x - 50 for v in by.values() for x in v) / mins),
            "causes": {k: {"n": len(v), "per_min": round(len(v) / mins, 2), "mean_ms": r1(st.mean(v)), "max_ms": max(v),
                           "lost_ms_min": r1(sum(x - 50 for x in v) / mins)}
                       for k, v in sorted(by.items(), key=lambda kv: -sum(x - 50 for x in kv[1]))},
            "ops": {k: {"n": len(v), "median_ms": r1(st.median([x for x in v if x is not None]))
                        if any(x is not None for x in v) else None} for k, v in sorted(opn.items())},
            "phase_ms_per_frame": {k: round(v / n, 2) for k, v in sorted((H.get("phases") or {}).items(),
                                                                         key=lambda kv: -kv[1]) if v / n >= 0.02}}


def summarize(out):
    m = json.load(open(os.path.join(out, "manifest.json")))
    S = {"label": m["label"], "note": m.get("note"), "cache": m.get("cache"), "commit": m["git"]["commit"],
         "dirty": m["git"]["dirty"], "wall_s": m.get("wall_s"), "drain": m.get("drain")}
    # frames
    ft = [float(x) for x in open(os.path.join(out, "game", "frames.txt")).read().split()] \
        if os.path.exists(os.path.join(out, "game", "frames.txt")) else []
    S["frames"] = frame_stats(ft)
    acc, k = 0.0, 0
    while k < len(ft) and acc < SKIP_S * 1000:
        acc += ft[k]
        k += 1
    S["frames_after_start"] = frame_stats(ft[k:])
    mv_p, hi_p = (os.path.join(out, "game", f) for f in ("moving.txt", "hitches.json"))
    if os.path.exists(mv_p) and os.path.exists(hi_p):
        mv = [float(x) for x in open(mv_p).read().split()]
        S["frames_moving"] = frame_stats(mv)
        S["frames_moving"]["lost_ms_min"] = r1(sum(x - 50 for x in mv if x > 50) / max(1e-9, sum(mv) / 60000.0))
        H = json.load(open(hi_p))
        S["hitches"] = hitch_stats(H)
        rb_p, er_p = (os.path.join(out, "game", f) for f in ("rebuilds.json", "engine_rebuilds.json"))
        if os.path.exists(rb_p):
            S["rebuilds"] = rebuild_stats(json.load(open(rb_p)), json.load(open(er_p)) if os.path.exists(er_p) else [],
                                          H, max(1e-9, (H.get("movingMs") or 0) / 60000.0), SKIP_S)
    S["engine_patches"] = m.get("engine_patches")
    # the world: how well the server kept up (tools/session_report.py on this run's log)
    lp0 = os.path.join(out, "server.log")
    if os.path.exists(lp0):
        try:
            r = subprocess.run([sys.executable, os.path.join(REPO, "tools", "session_report.py"), "--log", lp0,
                                "--no-record", "--json"], capture_output=True, text=True, timeout=120)
            sess = json.loads(r.stdout)
            sess = sess[-1] if isinstance(sess, list) else sess
            w = {}
            for key in ("terrain_s", "terrain_queue_s", "terrain_ready_s", "provisional_s", "road_tile_s",
                        "road_queue_s", "road_work_s", "trees_tile_s"):
                v = sess.get(key) or {}
                w[key] = {"median": v.get("median"), "p95": v.get("p95"), "max": v.get("max"), "n": v.get("n")}
            w["problems"] = sess.get("problems")
            w["loads"] = sess.get("loads")
            S["world"] = w
        except (OSError, ValueError, subprocess.SubprocessError, IndexError) as e:
            S["world"] = {"error": str(e)}
    # bins: engine CPU / GPU wait, Lua heap, the mod's parts per frame
    bins_p = os.path.join(out, "game", "bins.csv")
    if os.path.exists(bins_p):
        rows = [ln.rstrip("\n").split(",") for ln in open(bins_p)]
        hdr, rows = rows[0], [list(map(float, r)) for r in rows[1:] if len(r) == len(rows[0])]
        col = {h: i for i, h in enumerate(hdr)}
        nf = sum(r[col["frames"]] for r in rows) or 1
        w = [(r[col["frames"]], r) for r in rows if r[col["frames"]] > 0]
        cpu = [r[col["cpu_ms"]] for _n, r in w if r[col["cpu_ms"]] > 0]
        gpu = [r[col["gpu_wait_ms"]] for _n, r in w]
        lua_mb = [r[col["lua_mb"]] for r in rows]
        S["engine"] = {"cpu_ms_mean": r1(st.mean(cpu)) if cpu else None, "cpu_ms_p95": r1(q(cpu, .95)),
                       "gpu_wait_ms_mean": r1(st.mean(gpu)) if gpu else None}
        S["lua"] = {"mb_max": r1(max(lua_mb) if lua_mb else None), "mb_mean": r1(st.mean(lua_mb)) if lua_mb else None}
        parts = {}
        for h, i in col.items():
            if h.startswith("mod_"):
                k = h[4:]
                parts[k] = {"ms_per_frame": round(sum(r[i] for r in rows) / nf, 2),
                            "max": r1(max((r[col["modmax_" + k]] for r in rows), default=0))}
        S["mod_parts"] = dict(sorted(parts.items(), key=lambda kv: -kv[1]["ms_per_frame"]))
        sp = [r[col["speed"]] for r in rows if r[col["speed"]] < 2000]    # (a rebase frame's velocity holds the jump)
        z = [r[col["z"]] for r in rows]
        S["player"] = {"speed_max": r1(max(sp) if sp else None), "speed_median": r1(st.median(sp)) if sp else None,
                       "z_min": r1(min(z) if z else None), "z_max": r1(max(z) if z else None)}
    sp_p = os.path.join(out, "game", "spikes.json")
    if os.path.exists(sp_p):
        spikes = json.load(open(sp_p)) or []
        lead = {}
        for s in spikes:
            mod = s.get("mod") or {}
            if isinstance(mod, dict) and mod:
                k = max(mod, key=mod.get)
                lead[k] = lead.get(k, 0) + 1
            else:
                lead["(none)"] = lead.get("(none)", 0) + 1
        S["spikes"] = {"n": len(spikes), "led_by_mod_part": dict(sorted(lead.items(), key=lambda kv: -kv[1]))}
    # processes
    pp = os.path.join(out, "procs.jsonl")
    if os.path.exists(pp):
        samples = [json.loads(ln) for ln in open(pp)]
        roles, srv_pss, srv_cpu, avail, swap = {}, [], [], [], []
        for s in samples:
            avail.append(s.get("availMB") or 0)
            swap.append(s.get("swapMB") or 0)
            tp, tc, has_pss = 0, 0.0, False
            for role, a in s["roles"].items():
                b = roles.setdefault(role, {"n_max": 0, "cpu": [], "rss": [], "pss": [], "swap_max": 0})
                b["n_max"] = max(b["n_max"], a["n"])
                b["cpu"].append(a["cpu"])
                b["rss"].append(a["rss"])
                if "pss" in a:
                    b["pss"].append(a["pss"])
                    b["swap_max"] = max(b["swap_max"], a.get("swap", 0))
                if role != "game":
                    tc += a["cpu"]
                    if "pss" in a:
                        tp += a["pss"]
                        has_pss = True
            srv_cpu.append(tc)
            if has_pss:
                srv_pss.append(tp)
        S["server"] = {"pss_mb_mean": round(st.mean(srv_pss)) if srv_pss else None,
                       "pss_mb_max": max(srv_pss) if srv_pss else None,
                       "cpu_pct_mean": r1(st.mean(srv_cpu[1:])) if len(srv_cpu) > 1 else None,
                       "cpu_pct_p95": r1(q(srv_cpu[1:], .95))}
        pts = {}
        for T in CHECKPOINTS:
            near = [p for (t, p) in zip([x["t"] for x in samples if any("pss" in a for a in x["roles"].values())], srv_pss)
                    if abs(t - T) <= 5]
            pts[str(T)] = max(near) if near else None
        S["server"]["pss_mb_at"] = pts
        dt = [b["t"] - a["t"] for a, b in zip(samples, samples[1:])]
        cores = {}
        for d, smp in zip(dt, samples[1:]):
            for role, a in smp["roles"].items():
                cores[role] = cores.get(role, 0.0) + a["cpu"] / 100.0 * d
        S["server"]["cpu_core_s"] = round(sum(v for k, v in cores.items() if k != "game"))
        S["cpu_core_s"] = {k: round(v) for k, v in sorted(cores.items(), key=lambda kv: -kv[1])}
        S["system"] = {"avail_mb_min": min(avail) if avail else None, "swap_mb_max": max(swap) if swap else None}
        S["roles"] = {role: {"procs": b["n_max"], "pss_mb_mean": round(st.mean(b["pss"])) if b["pss"] else None,
                             "pss_mb_max": max(b["pss"]) if b["pss"] else None, "rss_mb_max": max(b["rss"]),
                             "swap_mb_max": b["swap_max"], "cpu_pct_mean": r1(st.mean(b["cpu"][1:])) if len(b["cpu"]) > 1 else None,
                             "cpu_pct_max": r1(max(b["cpu"]))}
                      for role, b in sorted(roles.items(), key=lambda kv: -max(kv[1]["pss"] or kv[1]["rss"]))}
    # server events
    lp = os.path.join(out, "server.log")
    if os.path.exists(lp):
        counts = {k: 0 for k, _ in EVENTS}
        with open(os.path.join(out, "events.jsonl"), "w") as ev:
            for ln in open(lp, errors="replace"):
                for k, rx in EVENTS:
                    if rx.search(ln):
                        counts[k] += 1
                        ev.write(json.dumps({"kind": k, "line": ln.rstrip()[:400]}) + "\n")
                        break
        S["events"] = counts
    dp = os.path.join(out, "drive", "summary.json")
    if os.path.exists(dp):
        S["drive"] = json.load(open(dp))
    json.dump(S, open(os.path.join(out, "summary.json"), "w"), indent=1)
    open(os.path.join(out, "summary.md"), "w").write(render([S]))


# ---------------------------------------------------------------------------------------------- compare
ROWS = [
    ("frames", "fps"), ("frames", "p50"), ("frames", "p95"), ("frames", "p99"), ("frames", "p999"), ("frames", "max"),
    ("frames", "over33_min"), ("frames", "over50_min"), ("frames", "over100_min"),
    ("frames_after_start", "fps"), ("frames_after_start", "p99"), ("frames_after_start", "max"),
    ("frames_after_start", "over50_min"), ("frames_after_start", "over100_min"),
    ("frames_moving", "fps"), ("frames_moving", "p50"), ("frames_moving", "p99"), ("frames_moving", "max"),
    ("frames_moving", "over33_min"), ("frames_moving", "over50_min"), ("frames_moving", "over100_min"),
    ("frames_moving", "lost_ms_min"), ("hitches", "per_min"), ("hitches", "over100_min"), ("hitches", "lost_ms_min"),
    ("hitches", "moving_s"), ("hitches", "paused_s"), ("hitches", "self_ms_per_frame"),
    ("engine", "cpu_ms_mean"), ("engine", "cpu_ms_p95"), ("engine", "gpu_wait_ms_mean"),
    ("lua", "mb_max"), ("spikes", "n"),
    ("server", "pss_mb_mean"), ("server", "pss_mb_max"), ("server", "cpu_pct_mean"), ("server", "cpu_pct_p95"),
    ("server", "cpu_core_s"), ("drain", "cut_s"), ("drain", "drain_s"), ("drain", "idle_at_s"),
    ("system", "avail_mb_min"), ("system", "swap_mb_max"),
    ("player", "speed_median"), ("player", "z_max"),
]


def render(sums):
    def cell(v):
        return "-" if v is None else (f"{v:g}" if isinstance(v, (int, float)) else str(v))
    hdr = "| | " + " | ".join(f"{s['label']}" for s in sums) + " |"
    lines = [hdr, "|---" * (len(sums) + 1) + "|"]
    lines.append("| commit | " + " | ".join(s["commit"] + ("+" if s.get("dirty") else "") for s in sums) + " |")
    lines.append("| cache | " + " | ".join(cell(s.get("cache")) for s in sums) + " |")
    for g, k in ROWS:
        lines.append(f"| {g}.{k} | " + " | ".join(cell((s.get(g) or {}).get(k)) for s in sums) + " |")
    for T in CHECKPOINTS:
        lines.append(f"| server PSS at {T} s | " + " | ".join(
            cell(((s.get("server") or {}).get("pss_mb_at") or {}).get(str(T))) for s in sums) + " |")
    roles = []
    for s in sums:
        for r in (s.get("roles") or {}):
            if r not in roles:
                roles.append(r)
    for r in roles:
        lines.append(f"| {r} PSS mean / CPU % / core-s | " + " | ".join(
            (lambda x, c: f"{cell(x.get('pss_mb_mean'))} / {cell(x.get('cpu_pct_mean'))} / {cell(c)}" if x else "-")(
                (s.get("roles") or {}).get(r), (s.get("cpu_core_s") or {}).get(r)) for s in sums) + " |")
    parts = []
    for s in sums:
        for p in list(s.get("mod_parts") or {})[:8]:
            if p not in parts:
                parts.append(p)
    for p in parts:
        lines.append(f"| mod {p} ms/frame (max) | " + " | ".join(
            (lambda x: f"{x['ms_per_frame']:g} ({cell(x['max'])})" if x else "-")((s.get("mod_parts") or {}).get(p))
            for s in sums) + " |")
    causes, phases = [], []
    for s in sums:
        h = s.get("hitches") or {}
        causes += [c for c in h.get("causes") or {} if c not in causes]
        phases += [c for c in list(h.get("phase_ms_per_frame") or {})[:9] if c not in phases]
    for c in causes:
        lines.append(f"| hitches: {c}, a minute (mean / max ms) | " + " | ".join(
            (lambda x: f"{x['per_min']:g} ({cell(x['mean_ms'])} / {cell(x['max_ms'])})" if x else "0")(
                ((s.get("hitches") or {}).get("causes") or {}).get(c)) for s in sums) + " |")
    for c in phases:
        lines.append(f"| engine {c} ms/frame, not paused | " + " | ".join(
            cell(((s.get("hitches") or {}).get("phase_ms_per_frame") or {}).get(c)) for s in sums) + " |")
    lines.append("| engine patch library in the game | " + " | ".join(
        (lambda x: "-" if not x else "yes" if x.get("mapped") else "no")(s.get("engine_patches")) for s in sums) + " |")
    lines.append("| rebuilds a minute (engine mean / max ms) | " + " | ".join(
        (lambda x: f"{cell(x.get('per_min'))} ({cell((x.get('engine') or {}).get('mean_ms'))} / "
                   f"{cell((x.get('engine') or {}).get('max_ms'))})" if x else "-")(s.get("rebuilds")) for s in sums) + " |")
    kinds = sorted({c for s in sums for c in ((s.get("rebuilds") or {}).get("causes") or {})})
    for c in kinds:
        lines.append(f"| rebuilds: {c}, n (avoidable, over 50 ms, lost ms) | " + " | ".join(
            (lambda x: f"{x['n']} ({x['avoidable']}, {x['over50']}, {x['lost_ms']:g})" if x else "0")(
                ((s.get("rebuilds") or {}).get("causes") or {}).get(c)) for s in sums) + " |")
    for k in ("terrain_s", "terrain_ready_s", "provisional_s", "road_tile_s", "road_queue_s"):
        lines.append(f"| world.{k} median / p95 (n) | " + " | ".join(
            (lambda x: f"{cell(x.get('median'))} / {cell(x.get('p95'))} ({cell(x.get('n'))})" if x else "-")(
                ((s.get("world") or {}).get(k))) for s in sums) + " |")
    for k in ("road_tile_not_ready", "plans_waited", "plans_waited_worst_s", "stalls", "workers_restarted"):
        lines.append(f"| world.{k} | " + " | ".join(
            cell(((s.get("world") or {}).get("problems") or {}).get(k)) for s in sums) + " |")
    for k in ("boost", "memory", "recycle", "anchor", "warning", "error"):
        lines.append(f"| events.{k} | " + " | ".join(cell((s.get("events") or {}).get(k)) for s in sums) + " |")
    notes = [f"- {s['label']}: {s['note']}" for s in sums if s.get("note")]
    return "\n".join(lines) + ("\n\n" + "\n".join(notes) if notes else "") + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--out", required=True)
    r.add_argument("--seconds", type=float, default=60.0)
    r.add_argument("--cache", default="-", help="cold / warm / - (recorded in the manifest)")
    r.add_argument("--note", default="")
    r.add_argument("--teleport", help="lat,lon: teleport there first, wait for the world (api.ready), then --settle")
    r.add_argument("--settle", type=float, default=10.0, help="seconds after ready before the capture starts")
    r.add_argument("drive", nargs=argparse.REMAINDER, help="-- then tools/drive.py arguments (without --out)")
    rp = sub.add_parser("replay")
    rp.add_argument("--rec", required=True, help="a recording (.in.zst) from BNGE_HOST_RECORD")
    rp.add_argument("--out", required=True)
    rp.add_argument("--port", type=int, default=47613)
    rp.add_argument("--speed", type=float, default=1.0)
    rp.add_argument("--fast", action="store_true")
    rp.add_argument("--seconds", type=float, default=None, help="cut the replay after this many seconds (a short test)")
    rp.add_argument("--linger", type=float, default=30.0, help="seconds after the last frame (the server finishing)")
    rp.add_argument("--drain", action="store_true",
                    help="fixed work: frames stop at --seconds, the connection stays until the server is idle; "
                         "compare core-seconds and drain time (a CPU-bound server spends a fixed-length run whatever it does)")
    rp.add_argument("--drain-max", type=float, default=900.0, help="--drain gives up this many seconds after the cut")
    rp.add_argument("--cache", default="-")
    rp.add_argument("--note", default="")
    s = sub.add_parser("summary")
    s.add_argument("run")
    c = sub.add_parser("compare")
    c.add_argument("runs", nargs="+")
    a = ap.parse_args()
    if a.cmd == "record":
        a.drive = [x for x in a.drive if x != "--"] if a.drive else []
        record(a)
    elif a.cmd == "replay":
        replay(a)
    elif a.cmd == "summary":
        summarize(a.run)
        print(open(os.path.join(a.run, "summary.md")).read())
    else:
        sums = []
        for run in a.runs:
            p = os.path.join(run, "summary.json")
            if not os.path.exists(p):
                summarize(run)
            sums.append(json.load(open(p)))
        print(render(sums))


if __name__ == "__main__":
    main()
