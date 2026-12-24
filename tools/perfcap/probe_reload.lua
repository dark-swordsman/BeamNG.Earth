-- What be:reloadCollision's two undocumented arguments do (the stock core/dynamicProps.lua passes (false, true) and
-- (false, false)): time each form, and see whether a collider just made turns solid, and one just deleted stops being so.
-- docs/research/game-smooth-01-whats-left.md, 6D. Send it to a running game standing still on the BeamNG.Earth level:
--   mcp.py luafile tools/perfcap/probe_reload.lua      then poll:  mcp.py lua 'return BNGE_RP.poll()'
-- A copy of a loaded collision mesh is put 300 m over its place, a static ray finds a spot of it that collides, and each
-- form is tried REPS times there. 'none' (no call at all) and the plain call are the two controls. A rebuild of the
-- mod's own meanwhile spoils a try (counted, not used). Undocumented forms can crash the game: nothing else may be running.
if BNGE_RP and BNGE_RP.proxy then pcall(function() BNGE_RP.proxy:destroy() end) end
BNGE_RP = { state = 'starting', out = {}, now = '' }
local P = BNGE_RP
local REPS, LIFT, WATCH = 5, 300, 12
local FORMS = {
  { 'none', function() end },
  { 'plain', function() be:reloadCollision() end },
  { 'false,true', function() be:reloadCollision(false, true) end },
  { 'false,false', function() be:reloadCollision(false, false) end },
  { 'true,false', function() be:reloadCollision(true, false) end },
  { 'true,true', function() be:reloadCollision(true, true) end },
  { 'static', function() be:reloadStaticCollision() end },
}
local roads = require('beamngEarth/roads')
local frameMs, phys = 0, 0
local function wait(n) for _ = 1, n do coroutine.yield() end end

local src
local function make()
  local o = createObject('TSStatic')
  o:setField('shapeName', 0, src.shape)
  o:setField('collisionType', 0, 'Collision Mesh')
  o:setField('decalType', 0, 'None')
  o.canSave = false
  o:registerObject('')
  scenetree.MissionGroup:addObject(o)
  o:setPosRot(src.p.x, src.p.y, src.p.z + LIFT, src.q.x, src.q.y, src.q.z, src.q.w)
  return o
end
local function hit(x, y)          -- does the lifted copy collide at x, y?
  local top = src.top + LIFT + 20
  local len = src.top - src.bottom + 40
  local d = castRayStatic(vec3(x, y, top), vec3(0, 0, -1), len)
  return d ~= nil and d < len - 0.01
end
local function r1(x) return math.floor(x * 10 + 0.5) / 10 end
local function drop(o) o:delete() end
local function plain() be:reloadCollision(); wait(10) end

local function findSpot(id)
  local s = scenetree.findObjectById(id)
  if not s then return nil end
  local p, q = s:getPosition(), quat(s:getRotation())
  src = { shape = s:getField('shapeName', 0), p = vec3(p.x, p.y, p.z), q = q }
  local o = make()
  local b = o:getWorldBox()
  src.top, src.bottom = b.maxExtents.z - LIFT, b.minExtents.z - LIFT
  plain()
  local n, spot = 40, nil
  for i = 1, n - 1 do
    for j = 1, n - 1 do
      local x = b.minExtents.x + (b.maxExtents.x - b.minExtents.x) * i / n
      local y = b.minExtents.y + (b.maxExtents.y - b.minExtents.y) * j / n
      if hit(x, y) then spot = { x, y } break end
    end
    if spot then break end
  end
  drop(o); plain()
  if spot and hit(spot[1], spot[2]) then return nil end        -- (something else is up there)
  return spot
end

local function try(form, spot)
  local r = { solidBefore = hit(spot[1], spot[2]) }
  local o = make()
  wait(6)
  r.solidUncalled = hit(spot[1], spot[2])
  local n0 = roads.reloads()
  local function call(want)
    local t = hptimer()
    local ok, err = pcall(form[2])
    local callMs, worst, wphys, at = t:stopAndReset(), 0, 0, nil
    for f = 1, WATCH do
      wait(1)
      if f <= 4 then worst, wphys = math.max(worst, frameMs), math.max(wphys, phys) end
      if not at and hit(spot[1], spot[2]) == want then at = f end
    end
    return { call = r1(callMs), worstFrame = r1(worst), physics = r1(wphys), effectFrame = at or -1, err = not ok and tostring(err) or nil }
  end
  r.make = call(true)
  drop(o)
  r.delete = call(false)
  r.spoiled = roads.reloads() ~= n0
  plain()
  return r
end

local co = coroutine.create(function()
  local spot
  local g = scenetree.findObject('bngEarthRoads')
  local ids = {}
  for i = 0, (g and g:getCount() or 0) - 1 do
    local o = scenetree.findObjectById(g:idAt(i))
    if o and o:getClassName() == 'TSStatic' and o:getField('collisionType', 0) == 'Collision Mesh' then ids[#ids + 1] = g:idAt(i) end
  end
  for i = 1, math.min(#ids, 12) do
    spot = findSpot(ids[i])
    if spot then break end
  end
  if not spot then P.state = 'no usable collision mesh among ' .. #ids; return end
  P.shape = src.shape
  for _, form in ipairs(FORMS) do
    for rep = 1, REPS do
      P.now = form[1] .. ' ' .. rep
      log('I', 'bngeProbe', 'reloadCollision form ' .. P.now)      -- (the last line names the form if the game dies)
      local r = try(form, spot)
      r.form = form[1]
      P.out[#P.out + 1] = r
      wait(30)
    end
  end
  P.state = 'done'
end)

local clock, metrics = hptimer(), {}
local sink = {}
function sink:onPreRender()
  frameMs = clock:stopAndReset()
  phys = 0
  if pcall(Engine.Debug.getLastPerformanceMetrics, metrics) then phys = tonumber(metrics.PhysicsAndVLUA) or 0 end
  if coroutine.status(co) == 'dead' then return end
  P.state = P.state == 'starting' and 'running' or P.state
  local ok, err = coroutine.resume(co)
  if not ok then P.state = 'error: ' .. tostring(err) end
end
P.proxy = newExtensionProxy(nil, 'bnePrbReload')
P.proxy:submitEventSinks({ sink }, {})
function P.poll() return jsonEncode({ state = P.state, now = P.now, shape = P.shape, out = P.out }) end
return 'started'
