-- Debug only, off by default (docs/research/game-smooth-01-whats-left.md, 6B): why each be:reloadCollision ran, and how
-- many of the shape files the server sends for a road tile it already sent are byte for byte the ones the mod has.
--   require('beamngEarth/rebuildlog').set(true)     (false: off again), in the running game
-- Off: roads.partLog is nil; roads.lua tests that at a tile's arrival and at a rebuild, nothing per frame. On: every
-- arriving part's file is hashed in the frame it arrives (M.stats.hashMs / hashMaxMs): not for runs whose frame times count.
--
-- Each entry of roads.reloadLog() gets:
--   cause    what made it run: the kind of the nearest new collider (an urgent rebuild), else the most frequent kind
--   by       colliders new since the last rebuild, by kind:
--     driving   made because the car came near (parked, or made before and parked again)
--     new       a tile that arrived near the car for the first time
--     resend    a tile near the car sent again; its parts changed
--     same      ... its part's file and place are the ones already there: a rebuild that need not have been
--   trees    collision asked for by trees.lua and terrain patches (requests; a kind of its own in `cause`)
--   other    any other source (props, deletes near the car, a rebase ...)
--   avoidable  true: every new collider was `same` and nothing else asked
local M = { on = false }

local last = {}         -- tile or skin key -> { part -> { file hash, place } }: the last arrival's, dropped tiles' too

function M.reset()
  last = {}
  -- parts[kind of part][class] = arrivals; class: first, same, moved (same file, other place), changed, back (same as
  -- before, but the tile had been dropped)
  M.stats = { parts = {}, arrivals = 0, hashMs = 0, hashMaxMs = 0, noHash = 0, rebuilds = 0, avoidable = 0, causes = {} }
end
M.reset()

-- A file's content hash, or nil (replaced in tests).
function M.hash(path)
  local ok, h = pcall(function() return FS:hashFile(path) end)
  return ok and h and h ~= '' and tostring(h) or nil
end

local function place(e)
  local p = type(e.pos) == 'table' and e.pos or {}
  return string.format('%.17g,%.17g,%.17g,%.17g', tonumber(p[1]) or 0, tonumber(p[2]) or 0, tonumber(p[3]) or 0,
    tonumber(e.pivot) or 0)
end

-- Pure: the class of an arriving part. was: its last { hash, place } or nil; live: its tile is still there.
function M.classify(was, hash, at, live)
  if not was then return 'first' end
  if not hash or was[1] ~= hash then return 'changed' end
  if was[2] ~= at then return 'moved' end
  return live and 'same' or 'back'
end

local function arrived(key, t, parts, exact, live, tag)
  local t0 = os.clockhp and os.clockhp() or os.clock()
  local was, now = last[key] or {}, {}
  t.arrived = t.arrived or {}
  for what, e in pairs(parts) do
    if type(e) == 'table' and e.shape then
      local h = M.hash(e.shape)
      local x = exact and exact[what]
      if h and x then local hx = M.hash(x); h = hx and h .. '+' .. hx or nil end
      if not h then M.stats.noHash = M.stats.noHash + 1 end
      local at = place(e) .. (tag or '')
      local class = M.classify(was[what], h, at, live)
      now[what] = h and { h, at } or nil
      t.arrived[what] = class
      local s = M.stats.parts[what] or {}
      M.stats.parts[what] = s
      s[class] = (s[class] or 0) + 1
    end
  end
  last[key] = now
  M.stats.arrivals = M.stats.arrivals + 1
  local ms = ((os.clockhp and os.clockhp() or os.clock()) - t0) * 1000
  M.stats.hashMs, M.stats.hashMaxMs = M.stats.hashMs + ms, math.max(M.stats.hashMaxMs, ms)
end

-- A road geotile arrived (roads.onGeoTile): t its new record, live: it replaces one still there. near: within the reach
-- in which its colliders are made at once.
function M.tile(t, live, near)
  t.arrivedNear = near
  arrived('t' .. tostring(t.gkey), t, t.parts, t.exactShape, live)
end

-- A geotile's skin arrived (roads.onSkin): t.skin its parts, live: it had one. tag: the anchor and its height step (a
-- part's place depends on them).
function M.skin(t, live, near, tag)
  t.arrivedNear = near
  local parts = {}
  for what, e in pairs(t.skin or {}) do if type(e) == 'table' and e.shape then parts[what] = e end end
  arrived('s' .. tostring(t.gkey), t, parts, nil, live, tag)
end

-- Pure: the kind of a new collider, its queue entry q and tile t. seen: it was solid once before.
function M.kindOf(q, t, seen)
  if seen or not t or not t.arrivedNear then return 'driving' end
  local class = t.arrived and t.arrived[q.what]
  if class == 'same' then return 'same' end
  if class == 'changed' or class == 'moved' then return 'resend' end
  return 'new'
end

local TREES = { request = true, requestLate = true }
local TILES = { tile = true, tileNear = true, delete = true }   -- (delete: the replaced part's own object going)

-- A collision rebuild (roads.lua logReload): e its log entry, colliders the new ones, gapOf(c) a collider's distance (m).
function M.rebuild(e, colliders, gapOf)
  local by, near = {}, {}
  for _, c in ipairs(colliders) do
    local q = c[2] or {}
    local k = M.kindOf(q, q.tile, q.wasSolid)
    q.wasSolid = true
    by[k] = (by[k] or 0) + 1
    local ok, d = pcall(gapOf, c)
    if ok and d and d < (near[k] or math.huge) then near[k] = d end
  end
  local trees, other, tilesOnly = 0, 0, true
  for s, n in pairs(e.src or {}) do
    if TREES[s] then trees = trees + n elseif not TILES[s] then other = other + n end
    if not TILES[s] then tilesOnly = false end
  end
  -- (the trees' distance: e.ext their boxes', e.late their late cells'; -1: none)
  for _, d in ipairs({ e.ext or -1, e.late or -1 }) do
    if trees > 0 and d >= 0 and d < (near.trees or math.huge) then near.trees = d end
  end
  local cause, best
  if e.why == 'urgent' then
    for _, k in ipairs({ 'driving', 'new', 'resend', 'same', 'trees' }) do
      if near[k] and (not best or near[k] < best) then cause, best = k, near[k] end
    end
  end
  if not cause then
    best = 0
    for _, k in ipairs({ 'driving', 'new', 'resend', 'same' }) do
      if (by[k] or 0) > best then cause, best = k, by[k] end
    end
    if trees > best then cause, best = 'trees', trees end
    if other > best then cause = 'other' end
  end
  e.by, e.trees, e.other, e.cause = by, trees, other, cause or 'other'
  e.avoidable = #colliders > 0 and by.same == #colliders and tilesOnly
  M.stats.rebuilds = M.stats.rebuilds + 1
  M.stats.causes[e.cause] = (M.stats.causes[e.cause] or 0) + 1
  if e.avoidable then M.stats.avoidable = M.stats.avoidable + 1 end
end

function M.set(on)
  M.on = on and true or false
  if M.on then M.reset() end          -- (parts that came before are `first` at their next arrival)
  require('beamngEarth/roads').partLog = M.on and M or nil
  return M.on
end

return M
