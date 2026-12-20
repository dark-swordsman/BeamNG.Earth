-- perfcap: the in-game half of a standard performance capture (tools/perfcap/perfcap.py sends this through MCP
-- run_lua; an extension-proxy event sink like tools/framerec.lua, no mod file). Per frame (onPreRender): the wall
-- frame interval (hptimer), dtSim, the engine's CPU time and GPU wait, the mod's parts (beamngEarth_core.frameMarks)
-- and the Lua heap. Frames are folded into BIN_MS bins (count, sum, max, the parts' sums and maxima, Lua MB at the
-- end, the player's speed and height); frames over SPIKE_MS are kept whole with the engine's phases. Frames that
-- held harness MCP work (tools/drive.py's BNGE_DRIVE.harnessTag, perfmon's tag) are counted apart.
--   PCAP.start({ bin = 100, spike = 50 })   -> 'started'
--   PCAP.stop()                             -> JSON { frames, bins }
--   PCAP.dump(dir)                          -> bins.csv, spikes.json and frames.txt (each non-harness frame's ms)
--                                              written to dir ('/temp/perfcap/...')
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
  return jsonEncode({ bins = #(R.bins or {}), spikes = #(R.spikes or {}), dir = dir })
end

return 'loaded'
