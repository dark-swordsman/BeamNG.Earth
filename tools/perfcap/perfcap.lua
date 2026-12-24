-- perfcap: the in-game half of a standard performance capture (tools/perfcap/perfcap.py sends this through MCP
-- run_lua; an extension-proxy event sink like tools/framerec.lua, no mod file). Per frame (onPreRender): the wall
-- frame interval (hptimer), dtSim, the engine's CPU time and GPU wait, the mod's parts (beamngEarth_core.frameMarks)
-- and the Lua heap. Frames are folded into BIN_MS bins (count, sum, max, the parts' sums and maxima, Lua MB at the
-- end, the player's speed and height); frames over SPIKE_MS are kept whole with the engine's phases. Frames that
-- held harness MCP work (tools/drive.py's BNGE_DRIVE.harnessTag, perfmon's tag) are counted apart.
-- Also: the mod's own hitch list (core.hitches: each frame over 50 ms with the parts and engine phases of that same
-- frame; spikes.json's intervals run from draw to draw, so theirs can name the frame before), taken here every frame so
-- none is lost, with the ground operations of the frame (OPS: wrapped while capturing, timed); whether the game was
-- paused (the mod's holds) in each frame; the engine's phases summed over the unpaused frames. selfMs: what this costs.
--   PCAP.start({ bin = 100, spike = 50 })   -> 'started'
--   PCAP.stop()                             -> JSON { frames, bins }
--   PCAP.dump(dir)                          -> bins.csv, spikes.json, frames.txt (each non-harness frame's ms),
--                                              moving.txt (those of them not paused) and hitches.json, written to dir
--                                              ('/temp/perfcap/...')
local R = rawget(_G, 'PCAP') or {}
PCAP = R

local function newClock()
  local t = hptimer()
  local acc = 0
  t:stopAndReset()
  return function() acc = acc + t:stopAndReset(); return acc end
end

local function varnum(name)
  local ok, v = pcall(function() return VariableRegistry.get(name, -1) end)
  v = ok and tonumber(v) or nil
  return (v and v >= 0) and v or nil
end

local function engineMetrics()
  if not (Engine and Engine.Debug and Engine.Debug.getLastPerformanceMetrics) then return nil end
  local m = {}
  if not pcall(Engine.Debug.getLastPerformanceMetrics, m) then return nil end
  local o = {}
  for k, v in pairs(m) do
    if type(v) == 'number' and v >= 0.5 and not k:find('^phys') and not k:find('^virt') then
      o[k] = math.floor(v * 10 + 0.5) / 10
    end
  end
  return o
end

local function newBin(t0)
  return { t0 = t0, n = 0, sum = 0, max = 0, h = 0, cpu = 0, cpun = 0, gpu = 0, gpun = 0, o33 = 0, o50 = 0, o100 = 0,
           marks = {}, mmax = {} }
end

-- The ground operations timed: module -> functions called through its table.
local OPS = { ['beamngEarth/terrain'] = { 'load', 'swap', 'setBase', 'reswap' } }
local function unwrapOps()
  for _, w in ipairs(R.wrapped or {}) do if w.mod[w.fn] == w.new then w.mod[w.fn] = w.old end end
  R.wrapped = {}
end
local function wrapOps()
  unwrapOps()
  for name, fns in pairs(OPS) do
    local mod = package.loaded[name]
    for _, fn in ipairs(mod and fns or {}) do
      local old = mod[fn]
      if type(old) == 'function' then
        local t = hptimer()
        local new = function(...)
          t:stopAndReset()
          local a, b, c = old(...)
          R.ops[#R.ops + 1] = { op = fn, ms = math.floor(t:stopAndReset() * 10 + 0.5) / 10, f = R.fno,
            arg = tostring((...)):match('[^/]*$'), mats = type(mod.slots) == 'table' and #mod.slots or nil }
          return a, b, c
        end
        mod[fn] = new
        R.wrapped[#R.wrapped + 1] = { mod = mod, fn = fn, old = old, new = new }
      end
    end
  end
end

local function paused()
  local a = rawget(_G, 'simTimeAuthority')
  return a and a.getPause and a.getPause() and true or false
end

function R.start(cfg)
  if R.proxy then pcall(function() R.proxy:destroy() end) end
  cfg = cfg or {}
  R.binMs = cfg.bin or 100
  R.spikeMs = cfg.spike or 50
  R.clock = newClock()
  R.bins, R.spikes, R.names, R.frames, R.ms = {}, {}, {}, 0, {}
  R.bin = newBin(0)
  R.last = nil
  R.prevHarness = false
  R.fno, R.ops, R.hitches, R.moving, R.movingMs, R.pausedMs = 0, {}, {}, {}, 0, 0
  R.phase, R.phaseN, R.selfMs = {}, 0, 0
  R.rebuilds, R.rebuildLast = {}, nil
  R.t0 = os.time()
  pcall(wrapOps)
  do local c = rawget(_G, 'beamngEarth_core'); if c and c.hitches then c.hitches() end end
  local scratch, selfT = {}, hptimer()
  local roads = package.loaded['beamngEarth/roads']
  local sink = {}
  function sink:onPreRender(dtReal, dtSim)
    local now = R.clock()
    local last = R.last
    R.last = now
    if not last then return end
    local ms = now - last              -- the frame that just ended (wall clock)
    local d = rawget(_G, 'BNGE_DRIVE')
    local harness = R.prevHarness      -- (its MCP work lands in the frame after the tag: perfmon / drive.py)
    R.prevHarness = (d and d.harnessTag) and true or false
    local core = rawget(_G, 'beamngEarth_core')
    local fm = core and core.frameMarks and core.frameMarks()
    selfT:stopAndReset()
    R.fno = R.fno + 1
    local isPaused = paused()
    if core and core.hitches then
      for _, h in ipairs(core.hitches()) do       -- (noted in this frame's onUpdate: the frame before)
        h.t, h.f, h.paused = math.floor(now) / 1000, R.fno, isPaused or nil
        h.harness = (harness or R.prevHarness) or nil
        h.msg, h.msgMs = R.slowMsg, R.slowMsgMs     -- (that frame's slow server message, >= 20 ms: core's own record)
        R.hitches[#R.hitches + 1] = h
      end
    end
    local slow = core and core._netq and core._netq.lastSlow
    if slow and slow.at ~= R.slowAt then R.slowAt, R.slowMsg, R.slowMsgMs = slow.at, slow.type, math.floor(slow.ms + 0.5)
    else R.slowMsg, R.slowMsgMs = nil, nil end
    if roads and roads.reloads then
      local n = roads.reloads()
      if R.reloadN and n ~= R.reloadN then
        R.ops[#R.ops + 1] = { op = 'reloadCollision', f = R.fno }
        local lg = roads.reloadLog and roads.reloadLog()      -- (why: roads.lua's own record of it)
        local e = lg and lg[#lg]
        if e and e ~= R.rebuildLast then
          R.rebuildLast = e
          R.rebuilds[#R.rebuilds + 1] = { t = math.floor(now) / 1000, f = R.fno, e = e }
        end
      end
      R.reloadN = n
    end
    if not isPaused and not harness then
      R.moving[#R.moving + 1] = math.floor(ms * 10 + 0.5) / 10
      R.movingMs = R.movingMs + ms
      if pcall(Engine.Debug.getLastPerformanceMetrics, scratch) then
        for k, v in pairs(scratch) do
          if type(v) == 'number' and v > 0 and not k:find('^phys') and not k:find('^virt') then
            R.phase[k] = (R.phase[k] or 0) + v
          end
        end
        R.phaseN = R.phaseN + 1
      end
    elseif isPaused then R.pausedMs = R.pausedMs + ms end
    R.selfMs = R.selfMs + selfT:stopAndReset()
    local b = R.bin
    if now - b.t0 >= R.binMs then
      local veh = getPlayerVehicle(0)
      b.v = veh and veh:getVelocity():length() or 0
      b.z = veh and veh:getPosition().z or 0
      b.lua = collectgarbage('count') / 1024
      R.bins[#R.bins + 1] = b
      b = newBin(now)
      R.bin = b
    end
    R.frames = R.frames + 1
    if harness then b.h = b.h + 1; return end
    R.ms[#R.ms + 1] = math.floor(ms * 10 + 0.5) / 10
    b.n = b.n + 1
    b.sum = b.sum + ms
    if ms > b.max then b.max = ms end
    if ms > 33.4 then b.o33 = b.o33 + 1 end
    if ms > 50 then b.o50 = b.o50 + 1 end
    if ms > 100 then b.o100 = b.o100 + 1 end
    local c = varnum('$fps::cpuTime')
    if c then b.cpu = b.cpu + c; b.cpun = b.cpun + 1 end
    local g = varnum('$fps::waitForGPU')
    if g then b.gpu = b.gpu + g; b.gpun = b.gpun + 1 end
    if fm then
      for k, v in pairs(fm) do
        if not R.names[k] then R.names[k] = true end
        b.marks[k] = (b.marks[k] or 0) + v
        if v > (b.mmax[k] or 0) then b.mmax[k] = v end
      end
    end
    if ms > R.spikeMs then
      local mk = {}
      if fm then for k, v in pairs(fm) do if v >= 0.5 then mk[k] = math.floor(v * 10 + 0.5) / 10 end end end
      R.spikes[#R.spikes + 1] = { t = math.floor(now) / 1000, ms = math.floor(ms * 10 + 0.5) / 10, cpu = c,
                                  mod = mk, engine = engineMetrics() }
    end
  end
  R.proxy = newExtensionProxy(nil, 'bnePerfCap')
  R.proxy:submitEventSinks({ sink }, {})
  return 'started'
end

function R.stop()
  if R.proxy then pcall(function() R.proxy:destroy() end) end
  R.proxy = nil
  unwrapOps()
  return jsonEncode({ frames = R.frames or 0, bins = #(R.bins or {}), spikes = #(R.spikes or {}) })
end

local function f1(x) return string.format('%.2f', x or 0) end

function R.dump(dir)
  local names = {}
  for k in pairs(R.names or {}) do names[#names + 1] = k end
  table.sort(names)
  local hdr = { 't_s', 'frames', 'harness', 'ms_mean', 'ms_max', 'over33', 'over50', 'over100', 'cpu_ms', 'gpu_wait_ms',
                'lua_mb', 'speed', 'z' }
  for _, k in ipairs(names) do hdr[#hdr + 1] = 'mod_' .. k; hdr[#hdr + 1] = 'modmax_' .. k end
  local out = { table.concat(hdr, ',') }
  for _, b in ipairs(R.bins or {}) do
    local row = { string.format('%.1f', b.t0 / 1000), b.n, b.h, f1(b.n > 0 and b.sum / b.n or 0), f1(b.max),
                  b.o33, b.o50, b.o100, f1(b.cpun > 0 and b.cpu / b.cpun or nil), f1(b.gpun > 0 and b.gpu / b.gpun or nil),
                  f1(b.lua), f1(b.v), f1(b.z) }
    for _, k in ipairs(names) do row[#row + 1] = f1(b.marks[k]); row[#row + 1] = f1(b.mmax[k]) end
    out[#out + 1] = table.concat(row, ',')
  end
  writeFile(dir .. '/bins.csv', table.concat(out, '\n') .. '\n')
  writeFile(dir .. '/spikes.json', jsonEncode(R.spikes or {}))
  writeFile(dir .. '/frames.txt', table.concat(R.ms or {}, '\n') .. '\n')
  writeFile(dir .. '/moving.txt', table.concat(R.moving or {}, '\n') .. '\n')
  writeFile(dir .. '/hitches.json', jsonEncode({ hitches = R.hitches or {}, ops = R.ops or {}, phases = R.phase or {},
    msgCosts = rawget(_G, 'beamngEarth_core') and beamngEarth_core.netCosts and beamngEarth_core.netCosts() or nil,
    phaseFrames = R.phaseN, movingMs = R.movingMs, pausedMs = R.pausedMs, frames = R.fno, selfMs = R.selfMs }))
  local function loaded(name, field)
    local m = package.loaded['beamngEarth/' .. name]
    return type(m) == 'table' and m[field] or nil
  end
  writeFile(dir .. '/rebuilds.json', jsonEncode({ rebuilds = R.rebuilds or {}, parts = loaded('rebuildlog', 'stats'),
    logOn = loaded('rebuildlog', 'on') or false, refreshOn = loaded('refreshhold', 'ON') or false,
    refresh = loaded('refreshhold', 'stats'), aheadLeadS = loaded('roads', 'AHEAD_LEAD_S'),
    keepSame = loaded('roads', 'KEEP_SAME_SKIN') or false, skinsKept = loaded('roads', 'skinsKept') }))
  return jsonEncode({ bins = #(R.bins or {}), spikes = #(R.spikes or {}), hitches = #(R.hitches or {}), dir = dir })
end

return 'loaded'
