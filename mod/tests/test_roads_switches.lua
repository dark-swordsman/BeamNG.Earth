-- luajit mod/tests/test_roads_switches.lua
-- roads.lua's switches CAR_ONCE and TRIM_DATA against the code without them, on the same drive: a car through a grid of
-- road geotiles with corners, a stop, another car's collision island and a rebase.
--   CAR_ONCE: the same objects made and deleted in the same frames, the same collision rebuilds, far fewer calls that
--   ask the engine for the car.
--   TRIM_DATA: the same, and the other modules get the same rows at the first placing and at the rebase; a message's
--   table is never changed; the rows a rebase does not read are let go.
local dir = (arg[0]:match('^(.*)[/\\]') or '.')
local T = dofile(dir .. '/testlib.lua')
local S = dofile(dir .. '/stubs.lua')
local realLights = require('beamngEarth/nightlights')

local log, asked, frame, now
local function note(...)
  local s = { frame }
  for i = 1, select('#', ...) do s[#s + 1] = tostring((select(i, ...))) end
  log[#log + 1] = table.concat(s, ' ')
end
local function flat(v)
  if type(v) ~= 'table' then return type(v) == 'number' and string.format('%.17g', v) or tostring(v) end
  local ks, out = {}, {}
  for k in pairs(v) do ks[#ks + 1] = k end
  table.sort(ks, function(a, b) return tostring(a) < tostring(b) end)
  for _, k in ipairs(ks) do out[#out + 1] = tostring(k) .. '=' .. flat(v[k]) end
  return '{' .. table.concat(out, ',') .. '}'
end
for _, m in ipairs({ 'trees', 'parking', 'gasstations', 'pumpjacks', 'windturbines', 'ambience', 'speedtraps' }) do
  package.loaded['beamngEarth/' .. m] = setmetatable({ MATERIAL_FILES = m == 'gasstations' and {} or nil }, {
    __index = function(_, fn) return function(...)
      if fn:sub(1, 2) == 'on' or fn:sub(1, 5) == 'place' then
        local a = {}
        for i = 1, select('#', ...) do
          local v = select(i, ...)
          a[i] = (type(v) == 'table' and v.geodeticToWorld) and 'anchor' or flat(v)
        end
        note(m, fn, table.concat(a, ' '))
      end
    end end })
end
-- the lamps: what the module makes of its rows
package.loaded['beamngEarth/nightlights'] = setmetatable({
  lensGroups = realLights.lensGroups,
  onRows = function(key, items, groups)
    local lens, out = realLights.lensGroups(groups), {}
    for _, r in ipairs(items) do if type(r) == 'table' and lens[r[1]] then out[#out + 1] = r end end
    note('lamps', key, flat(out), flat(groups))
  end }, { __index = function() return function() end end })

readFile = function() return nil end
local realCreate = createObject
createObject = function(class)
  local o = realCreate(class)
  if class == 'TSStatic' then
    local reg, del = o.registerObject, o.delete
    o.registerObject = function(self, ...) note('make', self.fields.shapeName, self.fields.collisionType); return reg(self, ...) end
    o.delete = function(self, ...) note('delete', self.fields.shapeName); return del(self, ...) end
  end
  return o
end
local car
local veh = { getPosition = function() asked = asked + 1; return vec3(car.x, car.y, 0) end,
  getVelocity = function() return vec3(car.vx, car.vy, 0) end, getID = function() return 1 end, getId = function() return 1 end }
getPlayerVehicle = function() asked = asked + 1; return veh end
package.loaded['beamngEarth/stopwatch'] = {
  new = function() local t0 = now; return function() return now - t0 end end,
  clock = function() local t0 = now; return function() return now - t0 end end,
}
hptimer = function()
  local last = now
  return { stopAndReset = function() local e = now - last; last = now; return e end, stop = function() return now - last end }
end
be = be or {}
local geodesy = require('beamngEarth/geodesy')
local geotile = require('beamngEarth/geotile')
local gov = {}
function gov:try() return true end
function gov:charge() end
function gov:chargeMotion() end

local LAT, LON = 10.5, 20.5                                -- (no place: any point does)
local function message(key, clat, clon, i)
  local d = { h = key, frame = { clat, clon }, colliders = { bldcol = { { 50, 50, 0, 60, 60, 30 } } },
    props = { groups = { 'bench', 'lamplens', 'stop', 'high_mast_light' }, items = {} },
    talus = { groups = { 'rock' }, items = { { 0, 1, 2, 3, 0, 1, 1, 0 } } },
    guardrails = { groups = { 'guardrail' }, items = { { 0, 5, 6, 7, 0, 1, 1, 0 }, { 0, 8, 6, 7, 0, 1, 1, 0 } } },
    sound = { 1, 5, 6, 7, 20, 10, 5, 0.5 } }
  for j = 1, 12 do d.props.items[j] = { j % 4, j * 7, i, 3, j * 10, 1, 6, 0 } end
  if i % 2 == 0 then d.park = { { 10, 20, 3, 90 } } end
  if i % 3 == 0 then d.wells = { { 30, 40, 3, 45 } } end
  if i % 5 == 0 then d.speedTraps = { { 'a', 1, 2, 3, 40, 50, 60, 7, 8, 9 } } end
  if i % 7 == 0 then d.props.items = { { 0, 1, 2, 3, 0, 1, 6, 0 } } end      -- (no lamp)
  if i % 11 == 0 then d.props = nil end
  for _, w in ipairs({ 'bld', 'bldcol', 'signs' }) do
    d[w] = { shape = '/s/' .. key .. w .. '.cdae', pos = { -118, -118, 0 }, pivot = 20 }
  end
  return d
end

local function drive(set)
  log, asked, frame, now = {}, 0, 0, 0
  car = { x = -900, y = 0, vx = 25, vy = 0 }
  for id in pairs(S.objects) do S.objects[id] = nil end      -- (an empty scene: the last drive's objects)
  package.loaded['beamngEarth/roads'] = nil
  local roads = require('beamngEarth/roads')
  for k, v in pairs(set) do roads[k] = v end
  be.reloadCollision = function() note('reloadCollision') end
  roads.setGeo(true); roads.setSession('s1')
  local A, B = geodesy.newAnchor(LAT, LON), geodesy.newAnchor(LAT, LON + 0.02)
  local gx, gy = geotile.tileOf(LAT, LON)
  local i, msgs = 0, {}
  local function send(x, y, h)
    i = i + 1
    local key = geotile.key(x, y)
    local clat, clon = geotile.centre(17, x, y)
    local d = message(key, clat, clon, i)
    d.h = h or key
    msgs[#msgs + 1] = { d, flat(d) }
    T.check(roads.onTile({ anchorId = 1, key = key, data = d, path = 'x', n = 0, frame = { clat, clon }, h = d.h }, 1, A),
      'a tile taken in')
  end
  for x = gx - 4, gx + 4 do for y = gy - 4, gy + 4 do send(x, y) end end
  local aid, anchor = 1, A
  local function step(n)
    for _ = 1, n do
      frame, now = frame + 1, now + 20
      car.x, car.y = car.x + car.vx * 0.02, car.y + car.vy * 0.02
      roads.update(gov, aid, car, nil, anchor, 0.02, 0.02)
    end
  end
  step(1500)
  roads.setFoci({ { x = 300, y = 900, r = 120 } })
  car.vx, car.vy = 0, 25; step(700)
  send(gx + 1, gy + 1, 'new'); send(gx - 4, gy - 4, 'new')   -- a near and a far tile built again
  step(300)
  car.vx, car.vy = 0, 0; step(400)
  car.vx, car.vy = -30, 0; step(900)
  roads.setFoci({})
  local px, py = car.x, car.y
  local lat, lon = A:worldToGeodetic(px, py, 0)
  car.x, car.y = B:geodeticToWorld(lat, lon, 0)
  roads.replace(B, 2)
  aid, anchor = 2, B
  step(800)
  local same = true
  for _, m in ipairs(msgs) do if flat(m[1]) ~= m[2] then same = false end end
  T.check(same, 'no message table changed')
  return log, asked, roads
end

local function counts(l)
  local c = {}
  for _, s in ipairs(l) do local k = s:match('^%d+ (%S+)'); c[k] = (c[k] or 0) + 1 end
  return c
end
local base, askedBase = drive({})
local c = counts(base)
T.check((c.make or 0) > 200 and (c.delete or 0) > 20 and (c.lamps or 0) > 100, string.format(
  'the drive makes and deletes colliders and maps rows (%d made, %d deleted, %d lamp calls)', c.make or 0, c.delete or 0, c.lamps or 0))
local function same(a, name)
  local n = math.max(#a, #base)
  for i = 1, n do
    if a[i] ~= base[i] then
      T.check(false, name .. ': entry ' .. i .. ': ' .. tostring(a[i]):sub(1, 150) .. ' / ' .. tostring(base[i]):sub(1, 150))
      return
    end
  end
  T.check(true, name)
end
same(drive({}), 'the drive repeats itself')
local once, askedOnce = drive({ CAR_ONCE = true })
same(once, 'CAR_ONCE: every object, rebuild and row as without it, frame by frame')
T.check(askedOnce < askedBase / 5, string.format('CAR_ONCE: the car asked for %d times, %d without it', askedOnce, askedBase))
local trim = drive({ TRIM_DATA = true })
same(trim, 'TRIM_DATA: every object and row as without it, at the first placing and at the rebase')
same(drive({ TRIM_DATA = true, CAR_ONCE = true }), 'both')
do
  local roads = require('beamngEarth/roads')
  local d = message('k', 1, 2, 30)
  local r = roads.rebaseData(d)
  T.check(r.guardrails == nil and r.talus == nil and #r.props.items == 6 and #d.props.items == 12
    and r.park == d.park and r.sound == d.sound, 'rebaseData: only what a rebase reads')
end
T.done('test_roads_switches')
