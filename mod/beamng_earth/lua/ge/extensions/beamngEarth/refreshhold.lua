-- Experiment, off by default (docs/research/game-smooth-01-whats-left.md, 6C): the graded block that comes in place of
-- the one in use (server terrain_refresh) is a whole block swap, a frame of 80-90 ms, run inside the message handler
-- whatever else that frame does. On, it is held (core.lua st.refreshHeld) and
--   * dropped when the follow move takes the block away: one swap fewer,
--   * waits while such a move is ready and due within JOIN_S, MAX_S at most,
--   * else runs in a governor heavy slot (quiet frames round it), as a follow move does.
-- It runs at once, as before, whenever the car waits for it or there is no frame to protect (o.now).
--   require('beamngEarth/refreshhold').ON = true     (false: off again; one held then runs next frame)
-- Costs nothing per frame but a nil test while none is held. The ground ends up the same, up to MAX_S + a second later.
local M = {}
M.ON = false
M.JOIN_S = 3      -- a follow move due within this many seconds of driving takes the refresh's place
M.MAX_S = 3       -- a refresh waits for one at most this long: until then the car is on the ungraded block
M.stats = { held = 0, dropped = 0, waited = 0, slot = 0, atOnce = 0 }

-- Pure. o: valid (the block it is for is still in use), now (nothing to wait for), age (s held), ready (the follow
-- request is answered), dueS (s of driving until its commit distance). Returns
--   'drop'   'commit' (at once)   'ask' (a heavy slot, asked again each frame)   'wait'
function M.decide(o)
  if not o.valid then return 'drop' end
  if not M.ON or o.now then return 'commit' end
  if o.ready and (o.dueS or math.huge) <= M.JOIN_S and (o.age or 0) < M.MAX_S then return 'wait' end
  return 'ask'
end

return M
