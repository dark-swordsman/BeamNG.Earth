-- luajit mod/tests/test_rebuildlog.lua  (rebuildlog.lua: arriving parts classed, a rebuild's cause)
local dir = (arg[0]:match('^(.*)[/\\]') or '.')
local T = dofile(dir .. '/testlib.lua')
local roads = {}
package.loaded['beamngEarth/roads'] = roads
local R = require('beamngEarth/rebuildlog')
T.check(roads.partLog == nil and R.on == false, 'off by default')
R.set(true)
T.check(roads.partLog == R, 'on: roads.lua calls it')
local content = { ['/a'] = 'A', ['/b'] = 'A', ['/c'] = 'C' }
R.hash = function(p) return content[p] end
local function tile(shape, x) return { gkey = 'k', parts = { deckCol = { shape = shape, pos = { x or 1, 2, 3 }, pivot = 0 } } } end
local function arrive(shape, x, live, near)
  local t = tile(shape, x)
  R.tile(t, live, near ~= false)
  return t
end
T.check(arrive('/a', 1, false).arrived.deckCol == 'first', 'first')
T.check(arrive('/b', 1, true).arrived.deckCol == 'same', 'the same bytes under another name: same')
T.check(arrive('/b', 5, true).arrived.deckCol == 'moved', 'moved')
T.check(arrive('/c', 5, true).arrived.deckCol == 'changed', 'changed')
T.check(arrive('/c', 5, false).arrived.deckCol == 'back', 'dropped and back')
T.check(arrive('/missing', 5, true).arrived.deckCol == 'changed' and R.stats.noHash == 1, 'no hash: never called the same')

local function rebuild(why, src, ...)
  local e, cs = { why = why, src = src, ext = -1, late = -1 }, {}
  for i, c in ipairs({ ... }) do cs[i] = { i, c.q, d = c.d } end
  R.rebuild(e, cs, function(c) return c.d end)
  return e
end
local function col(shape, x, live, near, d) return { q = { what = 'deckCol', tile = arrive(shape, x, live, near) }, d = d } end
arrive('/a', 1, false)
local same = col('/a', 1, true, true, 10)
local e = rebuild('urgent', { tile = 1 }, same)
T.check(e.cause == 'same' and e.avoidable == true, 'only an unchanged part: avoidable')
e = rebuild('urgent', { tile = 1 }, same)
T.check(e.cause == 'driving' and e.avoidable == false, 'the same collider made again later: driving')
e = rebuild('urgent', { tile = 1 }, col('/a', 1, true, false, 10))
T.check(e.cause == 'driving', 'arrived far off, made as the car came: driving')
e = rebuild('urgent', { tile = 2 }, col('/a', 1, true, true, 50), col('/c', 1, true, true, 20))
T.check(e.cause == 'resend' and e.by.same == 1 and e.by.resend == 1 and not e.avoidable, 'urgent: the nearest names it')
e = rebuild('due', { request = 3 })
T.check(e.cause == 'trees' and e.trees == 3 and not e.avoidable, 'trees')
e = rebuild('deletes', {})
T.check(e.cause == 'other', 'nothing new: other')
T.check(R.stats.rebuilds == 6 and R.stats.avoidable == 1, 'counted')
R.set(false)
T.check(roads.partLog == nil, 'off again')
T.done('rebuildlog')
