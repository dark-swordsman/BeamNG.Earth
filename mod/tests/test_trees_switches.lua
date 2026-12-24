-- luajit mod/tests/test_trees_switches.lua
-- trees.lua's switches BAND_OWN, LEAN_ITEMS and KEEP_SOLID against the code without them, on the same drive: a car
-- through streamed tiles (trees, street furniture, guard rails, far clumps) round corners and back. No budget stops a
-- pass here, so what is in the scene can be compared after every frame.
--   BAND_OWN, LEAN_ITEMS: the same items made and removed, in the same order, in the same frames.
--   KEEP_SOLID: the same items drawn after every frame; every item solid without it is solid with it; no more than
--   KEEP_SOLID_MAX kept; fewer items made; nothing kept is left once the tiles go.
--   LATE_POINTS: the same items; each one made solid is asked for in a box or with a late point, none without a deadline.
--   MATCH_RESEND: a tile sent again with rows put in, taken out or moved shows what a new tile of those rows shows, with
--   only the changed items made and removed; the same rows again: no row looked at. A drive without resends: the same.
local dir = (arg[0]:match('^(.*)[/\\]') or '.')
local T = dofile(dir .. '/testlib.lua')
dofile(dir .. '/stubs.lua')

local now = 0
package.loaded['beamngEarth/stopwatch'] = {
  new = function() local t0 = now; return function() return now - t0 end end,
  clock = function() local t0 = now; return function() return now - t0 end end,
}
local scene, seq, made, removed       -- the items there { key -> solid }, the changes' hash, counts
local function hash(s)
  local h = seq
  for i = 1, #s do h = bit.tobit(bit.bxor(h, s:byte(i)) * 16777619) end
  seq = h
end
local bare, asked, late, solidMade = 0, nil, {}, nil     -- (LATE_POINTS: what asks for a rebuild)
local realCreate = createObject
createObject = function(class)
  local o = realCreate(class)
  if class == 'Forest' then
    local fd = {}
    function fd:createNewItem(d, m, sc)
      local name = tostring(d.name)
      local solid = name:sub(-2) ~= '_n'
      local k = string.format('%s %.3f %.3f %.4f', solid and name or name:sub(1, -3), m.p.x, m.p.y, sc)
      made = made + 1
      scene[k] = solid and 1 or 0
      hash('m' .. k .. tostring(solid))
      if solid and solidMade then solidMade[#solidMade + 1] = m.p end
      return { k = k }
    end
    function fd:removeItem(it)
      removed = removed + 1
      scene[it.k] = nil
      hash('r' .. it.k)
    end
    function o:getData() return fd end
  end
  return o
end
worldEditorCppApi = { createObject = function(class) return createObject(class) end }
Sim = { getDataBlockSet = function() return { addObject = function() end } end }
loadJsonMaterialsFile = function() end
MatrixF = function()
  return { setFromEuler = function(self, e) self.e = e end, setColumn = function() end,
    setPosition = function(self, p) self.p = vec3(p) end }
end
local heading = { x = 1, y = 0 }
local boxes = 0
package.loaded['beamngEarth/roads'] = {
  behindDir = function() return heading end,
  behindBy = function(p, d, cx, cy, half)
    return -((cx - p.x) * d.x + (cy - p.y) * d.y) - half * (math.abs(d.x) + math.abs(d.y))
  end,
  requestCollision = function(b) if b then boxes = boxes + 1; if asked then asked[#asked + 1] = b end else bare = bare + 1 end end,
  requestLate = function(pts) for i = 1, #pts, 2 do late[pts[i] .. ' ' .. pts[i + 1]] = true end end,
}

local seed
local function rnd() seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648 end
local VEG = { 'deciduous', 'conifer', 'shrub', 'rock', 'tuft', 'fern', 'conifer_clump', 'deciduous_clump' }
local FURN = { 'door', 'hydrant', 'bin', 'bench', 'polelamp', 'stop', 'signal', 'fence', 'speed50' }
local RAIL = { 'guardrail', 'guardrail_start', 'guardrail_end' }
local function rows(kind, tx, ty)
  seed = (tx + 500) * 7919 + (ty + 500) * 104729 + #kind
  local out = {}
  local function xy() return tx * 256 + rnd() * 256, ty * 256 + rnd() * 256 end
  if kind == 'veg' then
    for i = 1, 40 + math.floor(rnd() * 80) do
      local g = math.floor(rnd() * #VEG)
      local x, y = xy()
      -- (negative scale: a tree a far clump stands for)
      out[i] = { g, x, y, 0, rnd() * 360, (g <= 1 and rnd() < 0.5) and -1 or 1, g <= 1 and 3 + rnd() * 25 or 0.4 + rnd() * 3,
        rnd() }
    end
    return out, VEG
  elseif kind == 'p' then
    for i = 1, 20 + math.floor(rnd() * 30) do
      local x, y = xy()
      out[i] = { math.floor(rnd() * #FURN), x, y, 0, rnd() * 360, 1, 2, rnd() }
    end
    return out, FURN
  end
  for i = 1, 12 do
    local x, y = xy()
    out[i] = { math.floor(rnd() * #RAIL), x, y, 0, 0, 1, 1, rnd(), 1, 0, 0, 0, 1, 0, 0, 0, 1 }
  end
  return out, RAIL, 17
end

local modules = { 'trees', 'townsigns', 'vienna_convention_speed_signs' }
-- One drive with switches on; every(n, scene) after each frame. Returns made, removed, the sequence's hash, boxes, trees.
local function drive(on, every)
  for _, m in ipairs(modules) do package.loaded['beamngEarth/' .. m] = nil end
  scene, seq, made, removed, boxes, now = {}, 2166136261 % 2147483648, 0, 0, 0, 0
  seq = bit.tobit(seq)
  local trees = require('beamngEarth/trees')
  for k, v in pairs(on) do
    assert(trees[k] ~= nil, 'no switch ' .. k)
    trees[k] = v
  end
  trees.PER_FRAME, trees.ROWS_PER_FRAME, trees.SHAPE_ITEMS_PER_FRAME, trees.FORESTS_PER_FRAME = 1e9, 1e9, 1e9, 1e9
  local p = { x = 128, y = 128, z = 0, speed = 17, vx = 17, vy = 0 }
  local legs = { { 1, 0, 900 }, { 0, 1, 700 }, { -1, 0, 600 }, { 0, -1, 900 }, { 1, 0, 1500 }, { -1, 0, 700 } }
  local live, n = {}, 0
  local function stream()
    local cx, cy = math.floor(p.x / 256), math.floor(p.y / 256)
    for tx = cx - 8, cx + 8 do
      for ty = cy - 8, cy + 8 do
        local d = math.max(math.abs(tx - cx), math.abs(ty - cy))
        local k = tx .. '_' .. ty
        if d <= 6 and not live[k] then
          live[k] = true
          for _, kind in ipairs({ 'veg', 'p', 'g' }) do
            local r, g, s = rows(kind, tx, ty)
            trees.onRows(1, (kind == 'veg' and '' or kind) .. k, r, g, s)
          end
        elseif d > 7 and live[k] then
          live[k] = nil
          for _, kind in ipairs({ '', 'p', 'g' }) do trees.dropKey('1:' .. kind .. k) end
        end
      end
    end
  end
  for _, leg in ipairs(legs) do
    heading = { x = leg[1], y = leg[2] }
    p.vx, p.vy = leg[1] * 17, leg[2] * 17
    for _ = 1, leg[3] / 8 do
      p.x, p.y = p.x + leg[1] * 8, p.y + leg[2] * 8
      if n % 10 == 0 then stream() end
      n = n + 1
      now = now + 470
      trees.update(1, p, nil, nil)
      if every then every(n, scene, trees, p) end
    end
  end
  return made, removed, seq, boxes, trees
end

local function copy(s) local o = {}; for k, v in pairs(s) do o[k] = v end return o end
local base = {}
local bMade, bRemoved, bSeq, bBoxes = drive({}, function(n, s) base[n] = copy(s) end)
T.check(bMade > 5000 and #base > 600, 'the drive makes items (' .. bMade .. ' over ' .. #base .. ' frames)')

for _, sw in ipairs({ { BAND_OWN = true }, { LEAN_ITEMS = true }, { MATCH_RESEND = true }, { BAND_OWN = true, LEAN_ITEMS = true } }) do
  local names = {}
  for k in pairs(sw) do names[#names + 1] = k end
  table.sort(names)
  local name = table.concat(names, ' + ')
  local badAt = nil
  local m, r, h, b, trees = drive(sw, function(n, s)
    if badAt then return end
    for k, v in pairs(s) do if base[n][k] ~= v then badAt = n end end
    for k in pairs(base[n]) do if s[k] == nil then badAt = n end end
  end)
  T.check(badAt == nil, name .. ': the same items after every frame (first difference: frame ' .. tostring(badAt) .. ')')
  T.check(m == bMade and r == bRemoved and h == bSeq and b == bBoxes, name .. ': the same changes in the same order')
  if sw.BAND_OWN then
    T.check(trees.rowsTotal > 0, name .. ': rows looked at')
    name = name .. string.format(' (%d rows looked at)', trees.rowsTotal)
  end
  print('  ' .. name .. ': equal')
end

do    -- KEEP_SOLID
  local drawnBad, solidBad, over, extra = nil, nil, 0, 0
  local m, _, _, b, trees = drive({ KEEP_SOLID = true }, function(n, s, t)
    local more = 0
    for k, v in pairs(s) do
      local o = base[n][k]
      if o == nil then drawnBad = drawnBad or n elseif v > o then more = more + 1 elseif v < o then solidBad = solidBad or n end
    end
    for k in pairs(base[n]) do if s[k] == nil then drawnBad = drawnBad or n end end
    if t.keptSolid > t.KEEP_SOLID_MAX then over = over + 1 end
    if more > extra then extra = more end
    if more > t.KEEP_SOLID_MAX then over = over + 1 end
  end)
  T.check(drawnBad == nil, 'KEEP_SOLID: the same items drawn after every frame (' .. tostring(drawnBad) .. ')')
  T.check(solidBad == nil, 'KEEP_SOLID: what was solid is solid (' .. tostring(solidBad) .. ')')
  T.check(extra > 0 and over == 0, 'KEEP_SOLID: some items kept solid, KEEP_SOLID_MAX at most (' .. extra .. ')')
  T.check(m < bMade and b < bBoxes, string.format('KEEP_SOLID: fewer items made (%d -> %d) and boxes sent (%d -> %d)',
    bMade, m, bBoxes, b))
  print(string.format('  KEEP_SOLID: items made %d -> %d, boxes sent for a rebuild %d -> %d, at most %d more solid', bMade, m,
    bBoxes, b, extra))
  -- off again in the running game: the kept items turn as without it
  trees.KEEP_SOLID = false
  local p = { x = 128 + 1200, y = -372, z = 0, speed = 17, vx = 17, vy = 0 }
  for _ = 1, 4 do now = now + 470; trees.update(1, p, nil, nil) end
  T.check(trees.keptSolid == 0, 'KEEP_SOLID off again: nothing kept (' .. trees.keptSolid .. ')')
  trees.KEEP_SOLID = true
  for _ = 1, 4 do now = now + 470; p.x = p.x + 200; trees.update(1, p, nil, nil) end
  for _, t in pairs(trees.debugTiles()) do t.drop = true end
  trees.onRows(2, '0_0', { { 0, 1, 1, 0, 0, 1, 10, 0 } }, VEG)
  for _ = 1, 4 do now = now + 470; trees.update(2, p, nil, nil) end
  T.check(trees.keptSolid == 0, 'KEEP_SOLID: tiles gone, nothing counted as kept (' .. trees.keptSolid .. ')')
  trees.clear()
  T.check(trees.keptSolid == 0 and next(trees.debugTiles()) == nil, 'KEEP_SOLID: cleared')
end

do    -- LATE_POINTS
  asked, late, solidMade, bare = {}, {}, {}, 0
  local n, far, without, badAt = 0, 0, 0, nil
  local m, r, h, b = drive({ LATE_POINTS = true }, function(f, s)
    for k, v in pairs(s) do if base[f][k] ~= v then badAt = badAt or f end end
    for _, q in ipairs(solidMade) do
      n = n + 1
      local ok = late[q.x .. ' ' .. q.y]
      if ok then far = far + 1 end
      for _, bx in ipairs(asked) do
        if q.x >= bx[1] and q.x <= bx[4] and q.y >= bx[2] and q.y <= bx[5] then ok = true end
      end
      if not ok then without = without + 1 end
    end
    asked, late, solidMade = {}, {}, {}
  end)
  T.check(badAt == nil and m == bMade and r == bRemoved and h == bSeq and b == bBoxes, 'LATE_POINTS: the same items, in the same order')
  T.check(far > 50 and without == 0 and bare == 0, string.format(
    'LATE_POINTS: every item made solid has a deadline (%d, %d of them far out; %d without)', n, far, without))
  asked, solidMade = nil, nil
end

do    -- MATCH_RESEND
  package.loaded['beamngEarth/trees'] = nil
  local trees = require('beamngEarth/trees')
  trees.PER_FRAME, trees.ROWS_PER_FRAME, trees.SHAPE_ITEMS_PER_FRAME, trees.FORESTS_PER_FRAME = 1e9, 1e9, 1e9, 1e9
  local p = { x = 0, y = 0, z = 0, speed = 0, vx = 0, vy = 0 }
  local function settle() for _ = 1, 8 do now = now + 470; trees.update(1, p, nil, nil) end end
  -- what rows show on their own (a new tile in an empty scene)
  local function alone(r, g, s)
    trees.clear(); scene = {}
    trees.onRows(1, 'p0_0', r, g, s); settle()
    return copy(scene)
  end
  local function same(a, b)
    for k, v in pairs(a) do if b[k] ~= v then return false end end
    for k in pairs(b) do if a[k] == nil then return false end end
    return true
  end
  local function count(s) local n = 0; for _ in pairs(s) do n = n + 1 end return n end
  seed = 99
  local function edit(r, how)
    local out = {}
    for i, v in ipairs(r) do out[i] = v end
    if how == 'in' then table.insert(out, 3, { 1, 5.5, 6.5, 0, 0, 1, 2, 0.01 })
    elseif how == 'out' then table.remove(out, 2); table.remove(out, #out)
    elseif how == 'moved' then local v = {}; for i, x in ipairs(out[4]) do v[i] = x end; v[2] = v[2] + 1; out[4] = v
    elseif how == 'turned round' then for i = 1, #r do out[i] = r[#r + 1 - i] end
    elseif how == 'twice' then out[#out + 1] = r[1]          -- (the same row twice: two items at one spot)
    elseif how == 'none' then out = {} end
    return out
  end
  for _, kind in ipairs({ 'p', 'g', 'veg' }) do
    local r, g, s = rows(kind, 0, 0)
    for _, how in ipairs({ 'in', 'out', 'moved', 'turned round', 'twice', 'none', 'as it was' }) do
      local want = alone(edit(r, how), g, s)
      trees.MATCH_RESEND = true
      local from = alone(r, g, s)
      local m0, r0, n0 = made, removed, trees.rowsTotal
      trees.dropKey('1:p0_0')
      trees.onRows(1, 'p0_0', edit(r, how), g, s); settle()
      local name = 'MATCH_RESEND: ' .. kind .. ' rows, ' .. how
      if how ~= 'twice' then T.check(same(scene, want), name .. ': shown as a new tile of these rows') end
      local changed = 0
      for k in pairs(want) do if from[k] == nil then changed = changed + 1 end end
      if how ~= 'twice' then
        T.check(made - m0 == changed, name .. ': only the new items made (' .. (made - m0) .. ', ' .. changed .. ' new)')
        T.check(removed - r0 == count(from) + changed - count(want), name .. ': only the gone ones removed')
      else T.check(made - m0 <= 1 and removed == r0, name .. ': one more at most') end
      if how == 'as it was' then T.check(trees.rowsTotal == n0, name .. ': no row looked at') end
      -- the items the gone rows had: none left over, and the tile goes whole
      trees.dropKey('1:p0_0'); settle()
      T.check(next(scene) == nil, name .. ': all gone with the tile')
      trees.MATCH_RESEND = false
    end
    -- the names in another order, the rows' numbers with them: the same items, none made; the old numbers under the new
    -- names: other items (but the middle name's)
    trees.MATCH_RESEND = true
    alone(r, g, s)
    local g2, r2 = {}, {}
    for i, n in ipairs(g) do g2[#g + 1 - i] = n end
    for i, v in ipairs(r) do
      r2[i] = {}
      for c, x in ipairs(v) do r2[i][c] = x end
      r2[i][1] = #g - 1 - v[1]
    end
    local m0 = made
    trees.onRows(1, 'p0_0', r2, g2, s); settle()
    T.check(made == m0, 'MATCH_RESEND: ' .. kind .. ' rows, the names in another order: nothing made')
    trees.onRows(1, 'p0_0', r, g, s); settle()
    trees.onRows(1, 'p0_0', r, g2, s); settle()
    local got = copy(scene)
    trees.MATCH_RESEND = false
    T.check(same(got, alone(r, g2, s)), 'MATCH_RESEND: ' .. kind .. ' rows of other groups: made anew')
  end
end

do    -- M.pick with and without tables: the same answer for every group, height and rank
  package.loaded['beamngEarth/trees'] = nil
  local trees = require('beamngEarth/trees')
  local bad, n = 0, 0
  for g in pairs(trees.CATALOG) do
    for h = 0.05, 45, 0.37 do
      for r = 0, 0.99, 0.137 do
        trees.LEAN_ITEMS = false
        local a1, a2, a3 = trees.pick(g, h, r)
        trees.LEAN_ITEMS = true
        local b1, b2, b3 = trees.pick(g, h, r)
        n = n + 1
        if a1 ~= b1 or a2 ~= b2 or a3 ~= b3 then bad = bad + 1 end
      end
    end
  end
  T.check(n > 100000 and bad == 0, 'LEAN_ITEMS: the same pick in ' .. n .. ' cases (' .. bad .. ' differ)')
end

T.done('test_trees_switches')
