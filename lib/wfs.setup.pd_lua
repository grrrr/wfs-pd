--[==[
[wfs.setup [text-name]] -- reads a JSON setup (doc/setup-format.md) and turns it into the configuration
messages of the WFS system (the same lines tools/wfsgen.py writes into a .wfs.txt file).

  load <file.json>   relative to the patch that contains the object, or an absolute path
  with a text name:  [text define <text-name>] gets "clear" and one "addline" per message, then the outlet
                     bangs (wfs.mcsystem~ uses this: [wfs.setup $0_cfg])
  without:           every message goes out of the outlet (e.g. into [s <ns>-cfg]), then "done"

A port of build_setup() and config_messages() of tools/wfsgen.py (the reference; tests/setuptest.py
compares both for all example setups). Needs pdlua (github.com/ben-wes/pd-lua for Pd >= 0.56).
]==]

local setup = pd.Class:new():register("wfs.setup")

function setup:initialize(sel, atoms)
  self.inlets = 1
  self.outlets = 1
  self.text = type(atoms[1]) == "string" and atoms[1] or nil
  -- pd.send to a name nobody listens to is an error in pdlua ("invalid atoms table"): bind a dummy receiver, so the
  -- start positions (see in_1_load) are harmless without a [r wfs-defsrc] in the patch
  self.defsrc_rcv = pd.Receive:new():register(self, "wfs-defsrc", "defsrc_ignore")
  return true
end

function setup:defsrc_ignore(sel, atoms) end

function setup:finalize()
  if self.defsrc_rcv then self.defsrc_rcv:destruct() end
end

-- ---------------------------------------------------------------- JSON (decode only)

local function json_decode(s)
  local pos = 1
  local function err(msg) error(string.format("JSON at %d: %s", pos, msg), 0) end
  local function ws() pos = s:find("[^ \t\r\n]", pos) or #s + 1 end
  local value
  local function str()
    pos = pos + 1
    local out = {}
    while true do
      local c = s:sub(pos, pos)
      if c == "" then err("unterminated string") end
      if c == '"' then pos = pos + 1; break end
      if c == "\\" then
        local e = s:sub(pos + 1, pos + 1)
        local map = { ['"'] = '"', ["\\"] = "\\", ["/"] = "/", b = "\b", f = "\f", n = "\n", r = "\r", t = "\t" }
        if map[e] then out[#out + 1] = map[e]; pos = pos + 2
        elseif e == "u" then
          local cp = tonumber(s:sub(pos + 2, pos + 5), 16) or err("bad \\u escape")
          out[#out + 1] = utf8.char(cp); pos = pos + 6
        else err("bad escape") end
      else
        out[#out + 1] = c; pos = pos + 1
      end
    end
    return table.concat(out)
  end
  function value()
    ws()
    local c = s:sub(pos, pos)
    if c == "{" then
      pos = pos + 1
      local t = {}
      ws()
      if s:sub(pos, pos) == "}" then pos = pos + 1; return t end
      while true do
        ws()
        if s:sub(pos, pos) ~= '"' then err("expected a key") end
        local k = str()
        ws()
        if s:sub(pos, pos) ~= ":" then err("expected ':'") end
        pos = pos + 1
        t[k] = value()
        ws()
        local d = s:sub(pos, pos)
        pos = pos + 1
        if d == "}" then return t end
        if d ~= "," then err("expected ',' or '}'") end
      end
    elseif c == "[" then
      pos = pos + 1
      local t, n = {}, 0
      ws()
      if s:sub(pos, pos) == "]" then pos = pos + 1; return t end
      while true do
        n = n + 1
        t[n] = value()        -- (a null leaves a hole at its index: [0.5, null, 0.4])
        ws()
        local d = s:sub(pos, pos)
        pos = pos + 1
        if d == "]" then return t end
        if d ~= "," then err("expected ',' or ']'") end
      end
    elseif c == '"' then return str()
    elseif s:sub(pos, pos + 3) == "true" then pos = pos + 4; return true
    elseif s:sub(pos, pos + 4) == "false" then pos = pos + 5; return false
    elseif s:sub(pos, pos + 3) == "null" then pos = pos + 4; return nil
    else
      local num = s:match("^-?%d+%.?%d*[eE]?[-+]?%d*", pos)
      if not num or num == "" then err("unexpected '" .. c .. "'") end
      pos = pos + #num
      return tonumber(num) or err("bad number " .. num)
    end
  end
  local v = value()
  ws()
  if pos <= #s then err("trailing characters") end
  return v
end

-- ---------------------------------------------------------------- helpers as in Python

local function pyround(x, nd)          -- Python's round(): half to even
  local m = 10 ^ (nd or 0)
  local y = x * m
  local f = math.floor(y)
  local r = y - f
  if r > 0.5 or (r == 0.5 and f % 2 == 1) then f = f + 1 end
  return f / m
end

local function median(t)
  local s = {}
  for i = 1, #t do s[i] = t[i] end
  table.sort(s)
  local n = #s
  if n % 2 == 1 then return s[(n + 1) // 2] end
  return (s[n // 2] + s[n // 2 + 1]) / 2
end

local function mean(t)
  local a = 0
  for i = 1, #t do a = a + t[i] end
  return a / #t
end

local function stable_sort(t, key)    -- Python's sorted(): stable
  for i = 1, #t do t[i] = { k = key(t[i]), i = i, v = t[i] } end
  table.sort(t, function(a, b) if a.k ~= b.k then return a.k < b.k end return a.i < b.i end)
  for i = 1, #t do t[i] = t[i].v end
  return t
end

local function get(t, k, d) if t[k] == nil then return d end return t[k] end

local function sub(a, b) return { a[1] - b[1], a[2] - b[2], a[3] - b[3] } end
local function add(a, b) return { a[1] + b[1], a[2] + b[2], a[3] + b[3] } end
local function mul(a, s) return { a[1] * s, a[2] * s, a[3] * s } end
local function dot(a, b) return a[1] * b[1] + a[2] * b[2] + a[3] * b[3] end
local function norm(a) return math.sqrt(dot(a, a)) end
local function dist3(a, b) return norm(sub(a, b)) end
local dist = dist3

local function unit(a, fb)
  local n = norm(a)
  if n > 1e-12 then return { a[1] / n, a[2] / n, a[3] / n } end
  fb = fb or { 0.0, 1.0, 0.0 }
  return { fb[1], fb[2], fb[3] }
end

local function p3(v)
  return { (v[1] or 0) + 0.0, (v[2] or 0) + 0.0, (v[3] or 0) + 0.0 }
end

local function Spk(pos, normal, weight, gain_db, array)
  return { pos = p3(pos), normal = normal and p3(normal) or nil, weight = weight, taper = 1.0,
           gain_db = gain_db or 0.0, array = array }
end

-- ---------------------------------------------------------------- geometry

local function expand_array(a, idx)   -- -> speakers (or a list of groups for modules), is_contour, closed
  local t = get(a, "type", "points")
  local g = get(a, "gain", 0.0)
  if type(g) == "table" then g = 0.0 end -- a list (one per speaker) is applied after the expansion
  g = g + 0.0
  local out = {}
  if t == "line" then
    local s, e, n = p3(a.start), p3(a["end"]), math.floor(a.n)
    for i = 0, n - 1 do
      out[#out + 1] = Spk(n > 1 and add(s, mul(sub(e, s), i / (n - 1))) or s, nil, nil, g, idx)
    end
    return out, true, false
  elseif t == "polygon" or t == "polyline" then
    local cs = {}
    for i, c in ipairs(a.corners) do cs[i] = p3(c) end
    local closed = t == "polygon" or get(a, "closed", false)
    local sp = a.spacing + 0.0
    local edges = {}
    for i = 1, #cs - 1 do edges[#edges + 1] = { cs[i], cs[i + 1] } end
    if closed then edges[#edges + 1] = { cs[#cs], cs[1] } end
    for k, ed in ipairs(edges) do
      local c0, c1 = ed[1], ed[2]
      local L = dist(c0, c1)
      local n = math.max(1, pyround(L / sp))
      if closed or get(a, "inset", true) then
        for i = 0, n - 1 do out[#out + 1] = Spk(add(c0, mul(sub(c1, c0), (i + 0.5) / n)), nil, nil, g, idx) end
      else
        local last = k == #edges
        for i = 0, n - 1 + (last and 1 or 0) do out[#out + 1] = Spk(add(c0, mul(sub(c1, c0), i / n)), nil, nil, g, idx) end
      end
    end
    return out, true, closed
  elseif t == "circle" then
    local n, r = math.floor(a.n), a.radius + 0.0
    local c = p3(get(a, "center", { 0, 0, 0 }))
    local a0 = math.rad(get(a, "start_az", 0.0))
    local span = math.rad(get(a, "span", 360.0))
    local closed = math.abs(span - 2 * math.pi) < 1e-9
    local step = closed and span / n or span / math.max(n - 1, 1)
    for i = 0, n - 1 do
      local az = a0 + i * step
      out[#out + 1] = Spk(add(c, { -math.sin(az) * r, math.cos(az) * r, 0.0 }), nil, nil, g, idx)
    end
    return out, true, closed
  elseif t == "module" or t == "modules" or t == "module_ring" then
    local n, sp = math.floor(a.n), a.spacing + 0.0
    local places = {}
    if t == "module" then
      places[1] = { p3(a.center), a.facing + 0.0 }
    elseif t == "modules" then
      for i, m in ipairs(a.placements) do places[i] = { p3(m.center), m.facing + 0.0 } end
    else
      local k, R = math.floor(a.count), a.radius + 0.0
      local c = p3(get(a, "center", { 0, 0, 0 }))
      local a0 = get(a, "start_az", 0.0) + 0.0
      for m = 0, k - 1 do
        local az = math.rad(a0 + 360.0 * m / k)
        places[#places + 1] = { add(c, { -math.sin(az) * R, math.cos(az) * R, 0.0 }), math.deg(az) + 180.0 }
      end
    end
    local rows = get(a, "rows", { { z = 0.0, shift = 0.0 } })
    local groups = {}
    for _, pl in ipairs(places) do
      local cen, f = pl[1], math.rad(pl[2])
      local axis = { math.cos(f), math.sin(f), 0.0 }
      local bar = {}
      for _, row in ipairs(rows) do
        for i = 0, n - 1 do
          local u = (i - (n - 1) / 2) * sp + get(row, "shift", 0.0)
          bar[#bar + 1] = { u, add(add(cen, mul(axis, u)), { 0.0, 0.0, get(row, "z", 0.0) + 0.0 }) }
        end
      end
      stable_sort(bar, function(b) return b[1] end)
      local grp = {}
      for i, b in ipairs(bar) do grp[i] = Spk(b[2], nil, nil, g, idx) end
      groups[#groups + 1] = grp
    end
    return groups, true, false, true
  elseif t == "points" then
    local nrm, w = a.normals, a.weights
    for i, p in ipairs(a.positions) do
      out[i] = Spk(p, nrm and nrm[i] or nil, w and w[i] or nil, g, idx)
    end
    return out, get(a, "contour", false) and true or false, get(a, "closed", false) and true or false
  elseif t == "sphere" then
    local n, r = math.floor(a.n), a.radius + 0.0
    local c = p3(get(a, "center", { 0, 0, 0 }))
    local zmin = get(a, "min_el", -90.0) + 0.0
    local golden = math.pi * (3 - math.sqrt(5))
    local zlo = math.sin(math.rad(zmin))
    for i = 0, n - 1 do
      local z = 1 - (i + 0.5) / n * (1 - zlo)
      local rr = math.sqrt(math.max(1 - z * z, 0))
      out[#out + 1] = Spk(add(c, { rr * math.cos(golden * i) * r, rr * math.sin(golden * i) * r, z * r }), nil, nil, g, idx)
    end
    return out, false, false
  end
  error("unknown array type " .. tostring(t), 0)
end

local function reversed(t) local r = {} for i = #t, 1, -1 do r[#r + 1] = t[i] end return r end
local function concat(a, b) local r = {} for _, v in ipairs(a) do r[#r + 1] = v end for _, v in ipairs(b) do r[#r + 1] = v end return r end
local function slice(t, i, j) local r = {} for k = i, j do r[#r + 1] = t[k] end return r end

local function join_contours(contours, tol_factor)
  local function spacing_at(c, last)
    local s = c.spk
    if #s < 2 then return 0.0 end
    if last then return dist(s[#s].pos, s[#s - 1].pos) end
    return dist(s[1].pos, s[2].pos)
  end
  local changed = true
  while changed do
    changed = false
    for i, a in ipairs(contours) do
      if not a.closed and a.joinable then
        for j, b in ipairs(contours) do
          if not b.closed and b.joinable then
            if i == j then
              local tol = tol_factor * math.max(spacing_at(a, true), spacing_at(b, false), 1e-6)
              if #a.spk > 2 and dist(a.spk[#a.spk].pos, a.spk[1].pos) <= tol then
                a.closed = true
                changed = true
              end
            else
              for _, rev in ipairs({ false, true }) do
                local bs = rev and reversed(b.spk) or b.spk
                local tol = tol_factor * math.max(spacing_at(a, true), #bs > 1 and dist(bs[1].pos, bs[2].pos) or 0, 1e-6)
                if dist(a.spk[#a.spk].pos, bs[1].pos) <= tol then
                  a.spk = concat(a.spk, bs)
                  table.remove(contours, j)
                  changed = true
                  break
                end
              end
            end
            if changed then break end
          end
        end
        if changed then break end
      end
    end
  end
  return contours
end

local function split_gaps(c, gap)
  local s = c.spk
  if #s < 3 then return { c } end
  local d = {}
  for i = 1, #s - 1 do d[#d + 1] = dist(s[i].pos, s[i + 1].pos) end
  if c.closed then d[#d + 1] = dist(s[#s].pos, s[1].pos) end
  local med = median(d)
  local function cutsof(dd)
    local r = {}
    for i, x in ipairs(dd) do if x > gap * med then r[#r + 1] = i end end   -- 1-based: gap after element i
    return r
  end
  local cuts = cutsof(d)
  if #cuts == 0 then return { c } end
  if c.closed then
    local k = cuts[1]  -- rotate so that the first gap is at the end
    s = concat(slice(s, k + 1, #s), slice(s, 1, k))
    d = concat(slice(d, k + 1, #d), slice(d, 1, k))
    cuts = cutsof(d)
  end
  local out, start = {}, 1
  for _, i in ipairs(cuts) do
    if i >= start then out[#out + 1] = { spk = slice(s, start, i), closed = false, joinable = false, taper = c.taper } end
    start = i + 1
  end
  if start <= #s then out[#out + 1] = { spk = slice(s, start, #s), closed = false, joinable = false, taper = c.taper } end
  return out
end

-- the setup's "hybrid" key (hybrid_spec in wfsgen.py): any table (also {}) or true enables it
local function hybrid_spec(h, fhi)
  if h == nil or h == false then return nil end
  if h == true then h = {} end
  local fr, mode = get(h, "freq", "auto"), get(h, "mode", "vbap")
  if mode ~= "window" and mode ~= "vbap" then error("hybrid mode " .. tostring(mode) .. ": window or vbap", 0) end
  return { fr == "auto" and fhi or fr + 0.0, get(h, "radius", 0.25) + 0.0, mode == "vbap" and 1 or 0 }
end

local function build_setup(spec)
  local dim3 = ({ ["3D"] = true, ["3"] = true })[string.upper(tostring(get(spec, "dim", "2.5D")))] or false
  local ref = p3(get(spec, "ref", { 0, 0, 0 }))
  local c = get(spec, "c", 343.0) + 0.0
  local taper_def = get(spec, "taper", 0.0) + 0.0
  local gap = get(spec, "gap", 2.5) + 0.0
  local contours, clouds, spks = {}, {}, {}
  local ch = 1
  for k0, a in ipairs(spec.arrays) do
    local s, is_contour, closed, grouped = expand_array(a, k0 - 1)
    local groups = grouped and s or { s }
    local flat = {}
    for _, grp in ipairs(groups) do for _, sp in ipairs(grp) do flat[#flat + 1] = sp end end
    local chans = a.channels
    local mx = -math.huge
    for i, sp in ipairs(flat) do
      if type(chans) == "table" then sp.channel = math.floor(chans[i])
      elseif chans ~= nil then sp.channel = math.floor(chans) + i - 1
      else sp.channel = ch + i - 1 end
      mx = math.max(mx, sp.channel)
    end
    ch = mx + 1
    for _, sp in ipairs(flat) do spks[#spks + 1] = sp end
    if a.delay ~= nil then error("array " .. (k0 - 1) .. ': "delay" was renamed "latency" (the speakers\' own latency)', 0) end
    if type(a.gain) == "table" then -- trim [dB] per speaker (wfsgen.py)
      if #a.gain ~= #flat then error("array " .. (k0 - 1) .. ": gain has " .. #a.gain .. " values for " .. #flat .. " speakers", 0) end
      for i, sp in ipairs(flat) do sp.gain_db = a.gain[i] + 0.0 end
    end
    if a.latency ~= nil then
      -- measured latency [ms] of the array's speakers (subs too): a number, or one per speaker (wfsgen.py)
      if type(a.latency) == "table" and #a.latency ~= #flat then
        error("array " .. (k0 - 1) .. ": latency has " .. #a.latency .. " values for " .. #flat .. " speakers")
      end
      for i, sp in ipairs(flat) do
        sp.latency = (type(a.latency) == "table" and a.latency[i] or a.latency) + 0.0
      end
    end
    if get(a, "role", "array") == "sub" then
      -- subwoofers: not part of the WFS geometry (spacing, weights, normals, hull); they count for the latency.
      -- directivity a + (1 - a) cos(theta) (name or a), "facing" azimuth (wfsgen.py)
      local d = get(a, "directivity", "omni")
      local da = ({ omni = 1.0, cardioid = 0.5, supercardioid = 0.37, hypercardioid = 0.25 })[d] or tonumber(d)
      if da == nil or da < 0 or da > 1 then error("directivity " .. tostring(d) .. ": a must lie in 0..1", 0) end
      local fc = a.facing and math.rad(a.facing + 0.0) or nil
      for _, sp in ipairs(flat) do
        sp.sub, sp.dir_a = true, da
        if fc then sp.facing = { -math.sin(fc), math.cos(fc), 0.0 } end
      end
    elseif is_contour then
      for _, grp in ipairs(groups) do
        contours[#contours + 1] = { spk = grp, closed = closed, joinable = get(a, "join", true) and not closed,
                                    taper = get(a, "taper", taper_def) + 0.0 }
      end
    else
      clouds[#clouds + 1] = flat
    end
  end
  local function proj(v) if dim3 then return v end return { v[1], v[2], 0.0 } end
  if not dim3 then dist = function(a, b) return dist3(proj(a), proj(b)) end end

  contours = join_contours(contours, get(spec, "join_tolerance", 1.6) + 0.0)
  local parts = {}
  for _, cc in ipairs(contours) do for _, p in ipairs(split_gaps(cc, gap)) do parts[#parts + 1] = p end end
  contours = parts

  local spacings = {}
  for _, cc in ipairs(contours) do
    local s, n = cc.spk, #cc.spk
    for i, sp in ipairs(s) do
      local prev = (i > 1 or cc.closed) and s[(i - 2) % n + 1] or nil
      local nxt = (i < n or cc.closed) and s[i % n + 1] or nil
      local dp = prev and dist(sp.pos, prev.pos) or nil
      local dn = nxt and dist(sp.pos, nxt.pos) or nil
      local ds
      if dp and dn then ds = 0.5 * (dp + dn) else ds = dp or dn or 1.0 end
      spacings[#spacings + 1] = ds
      if sp.weight == nil then sp.weight = ds * (dim3 and get(spec, "cell_height", ds) or 1.0) end
      if sp.normal == nil then
        local pa, pb = (prev or sp).pos, (nxt or sp).pos
        local tng = unit(proj(sub(pb, pa)), { 1.0, 0.0, 0.0 })
        local v = proj(sub(ref, sp.pos))
        local nn = sub(v, mul(tng, dot(v, tng)))
        if norm(nn) < 1e-9 then nn = { -tng[2], tng[1], 0.0 } end
        sp.normal = unit(nn)
      end
    end
    local L = cc.taper
    if L > 0 and not cc.closed and n > 1 then
      local arc = { 0.0 }
      for i = 2, n do arc[i] = arc[i - 1] + dist(s[i - 1].pos, s[i].pos) end
      local half0, half1 = 0.5 * dist(s[1].pos, s[2].pos), 0.5 * dist(s[n].pos, s[n - 1].pos)
      for i, sp in ipairs(s) do
        local e = math.min(arc[i] + half0, arc[n] - arc[i] + half1)
        sp.taper = math.sin(0.5 * math.pi * math.min(e / L, 1.0)) ^ 2
      end
    end
  end
  local nsub = 0
  for _, sp in ipairs(spks) do if sp.sub then nsub = nsub + 1 end end
  for _, sp in ipairs(spks) do   -- weight = the share of each sub; normal: given, facing or to ref; dcomp = 1 / D(ref)
    if sp.sub then
      local tr = unit(sub(ref, sp.pos))
      sp.weight = 1.0 / nsub
      sp.normal = sp.normal and unit(sp.normal) or sp.facing or tr
      local D = sp.dir_a + (1.0 - sp.dir_a) * dot(sp.normal, tr)   -- |D| >= 0.1, the sign kept (rear lobe)
      sp.dcomp = 1.0 / (D < 0 and -math.max(-D, 0.1) or math.max(D, 0.1))
    end
  end
  for _, cl in ipairs(clouds) do
    for _, sp in ipairs(cl) do
      if sp.normal == nil then sp.normal = unit(sub(ref, sp.pos)) end
      if sp.weight == nil then
        local d = {}
        for _, o in ipairs(cl) do if o ~= sp then d[#d + 1] = dist(sp.pos, o.pos) end end
        table.sort(d)
        local d4 = slice(d, 1, math.min(4, #d))
        local h = #d4 > 0 and mean(d4) or 1.0
        spacings[#spacings + 1] = h
        sp.weight = dim3 and h * h or h
      end
    end
  end
  local med_sp = #spacings > 0 and median(spacings) or 0.2

  local planes = {}
  local cos1 = math.cos(math.rad(1.0))
  for _, sp in ipairs(spks) do
    if not sp.sub then
      local n = dim3 and unit(sp.normal) or unit(proj(sp.normal))
      local d = dot(n, sp.pos)
      local dup = false
      for _, q in ipairs(planes) do
        if dot(q[1], n) > cos1 and math.abs(q[2] - d) < 0.01 then dup = true break end
      end
      if not dup then planes[#planes + 1] = { n, d } end
    end
  end
  local maxhull = math.floor(get(spec, "max_hull", 64))
  if #planes > maxhull then
    local stride, sel = #planes / maxhull, {}
    for i = 0, maxhull - 1 do sel[#sel + 1] = planes[math.floor(i * stride) + 1] end
    planes = sel
  end

  dist = dist3
  local pf = get(spec, "prefilter", {})
  local pft = get(pf, "type", "auto")
  local pftype = ({ off = 0, ["2.5D"] = 1, ["3D"] = 2 })[pft] or (dim3 and 2 or 1)
  local flo = get(pf, "flo", 100.0) + 0.0
  local fhi = get(pf, "fhi", "auto")
  fhi = fhi == "auto" and c / (2 * med_sp) or fhi + 0.0
  local K = 1000.0 / c
  local lat = get(spec, "latency", "auto")
  if lat == "auto" then
    local dmax, rmax = 0.0, 0.0
    for _, a in ipairs(spks) do
      for _, b in ipairs(spks) do dmax = math.max(dmax, dist(a.pos, b.pos)) end
      rmax = math.max(rmax, dist(a.pos, ref))
    end
    lat = math.ceil(K * math.max(dmax, 2 * rmax) + 1.0)
  end
  local rmin = get(spec, "rmin", "auto")
  if rmin == "auto" then
    local rr = {}
    for _, sp in ipairs(spks) do if not sp.sub then rr[#rr + 1] = dist(sp.pos, ref) end end
    rmin = pyround(math.min(2.0 * med_sp, 0.3 * median(rr)), 4)
  else
    rmin = rmin + 0.0
  end
  local maxdist = get(spec, "max_source_distance", 100.0) + 0.0
  -- measured speaker latencies: every speaker is delayed to the slowest one (dly >= 0, d0 unchanged); a sub gets it as its delay trim
  local lmax, maxdly = 0.0, 0.0
  for _, sp in ipairs(spks) do lmax = math.max(lmax, sp.latency or 0.0) end
  for _, sp in ipairs(spks) do
    sp.dly = lmax - (sp.latency or 0.0)
    if sp.sub then sp.trim, sp.dly = sp.dly, 0.0 end
    maxdly = math.max(maxdly, sp.dly, sp.trim or 0.0)
  end
  return {
    name = get(spec, "name", "wfs"), spk = spks, planes = planes, c = c, ref = ref, dim = dim3 and 1 or 0,
    d0 = lat + 0.0, rmin = rmin, pf = { pftype, flo, pyround(fhi, 1) }, hyst = get(spec, "hysteresis", 0.0) + 0.0,
    fsoft = get(spec, "focus_softness", 0.1) + 0.0, spacing = med_sp,
    maxdelay = math.ceil(lat + K * maxdist + maxdly),
    xover = nsub > 0 and get(get(spec, "crossover", {}), "freq", 120.0) + 0.0 or 0.0,   -- sub crossover [Hz]
    subpan = nsub > 0 and get(get(spec, "crossover", {}), "pan", 0.0) + 0.0 or 0.0,   -- direction-dependent weights
    hybrid = hybrid_spec(spec.hybrid, pyround(fhi, 1)),   -- {crossover Hz, radius m, mode 0 window / 1 vbap} or nil
  }
end

-- the configuration messages: lists of atoms, the selector first (config_messages() in wfsgen.py)
local function config_messages(S)
  local m = {}
  local function add_(...) m[#m + 1] = { ... } end   -- full precision (the .wfs.txt files have %.6g)
  add_("nspk", #S.spk)
  add_("c", S.c)
  add_("ref", S.ref[1], S.ref[2], S.ref[3])
  add_("dim", S.dim)
  add_("d0", S.d0)
  add_("rmin", S.rmin)
  add_("pf", S.pf[1], S.pf[2], S.pf[3])
  add_("hyst", S.hyst)
  add_("fsoft", S.fsoft)
  if S.subpan < 0 or S.subpan > 1 then error("crossover pan " .. S.subpan .. ": must lie in 0..1", 0) end
  if S.xover > 0 then
    if S.subpan > 0 then add_("xover", S.xover, S.subpan) else add_("xover", S.xover) end
  end
  for i, sp in ipairs(S.spk) do
    local w = sp.weight * sp.taper * 10 ^ (sp.gain_db / 20) * (sp.dcomp or 1.0)
    add_("spk", i - 1, sp.pos[1], sp.pos[2], sp.pos[3], sp.normal[1], sp.normal[2], sp.normal[3], w)
  end
  for i, sp in ipairs(S.spk) do add_("out", i - 1, sp.channel) end
  for i, sp in ipairs(S.spk) do if sp.sub then add_("sub", i - 1, sp.trim) end end   -- subwoofers: delay trim [ms]
  for i, sp in ipairs(S.spk) do if not sp.sub and sp.dly ~= 0 then add_("dly", i - 1, sp.dly) end end   -- latency compensation [ms]
  if S.subpan > 0 then   -- the direction ref -> sub of every sub (for the weights' normalisation)
    for _, sp in ipairs(S.spk) do
      if sp.sub then local u = unit(sub(sp.pos, S.ref)); add_("subdir", u[1], u[2], u[3]) end
    end
  end
  if S.hybrid then   -- the hybrid's defaults (and the capability: the engine builds the matrix for the high band)
    add_("hybridcfg", S.hybrid[1], S.hybrid[2], S.hybrid[3])
    if S.dim == 0 then   -- the horizontal positions of all array speakers (the VBAP pair is found among all of them)
      for _, sp in ipairs(S.spk) do
        if not sp.sub then add_("vpos", sp.pos[1], sp.pos[2]) end
      end
    end
  end
  add_("nhull", #S.planes)
  for k, q in ipairs(S.planes) do add_("hull", k - 1, q[1][1], q[1][2], q[1][3], q[2]) end
  add_("done")
  return m
end

-- ---------------------------------------------------------------- default source positions

-- JSON "sources": [[x, y, z], ...] (optional, at most 8) are the start positions of the virtual sources. Without,
-- 8 sources are spread along x over 2x the setup's width, centred on the speakers, 0.5 m behind the array (when the
-- speakers enclose the area: on a line through the centre), at the height of ref.
local function default_sources(spec, S)
  local out = {}
  if type(spec.sources) == "table" then
    for i, p in ipairs(spec.sources) do
      if i > 8 then break end
      out[i] = { p[1] or 0, p[2] or 0, p[3] or S.ref[3] }
    end
    return out
  end
  local x0, x1, y0, y1 = math.huge, -math.huge, math.huge, -math.huge
  for _, sp in ipairs(S.spk) do
    x0 = math.min(x0, sp.pos[1]); x1 = math.max(x1, sp.pos[1])
    y0 = math.min(y0, sp.pos[2]); y1 = math.max(y1, sp.pos[2])
  end
  local w = math.max(x1 - x0, 2)
  local y = (y1 - y0 > 0.5 * w) and (y0 + y1) / 2 or y1 + 0.5
  for i = 1, 8 do out[i] = { (x0 + x1) / 2 + (i - 4.5) * w / 4, y, S.ref[3] } end
  return out
end

-- ---------------------------------------------------------------- the object

function setup:in_1_load(atoms)
  local f = atoms[1]
  if type(f) ~= "string" then self:error("wfs.setup: load <file.json>") return end
  local path = (f:sub(1, 1) == "/" or f:match("^%a:[/\\]")) and f or self._canvaspath .. f
  local fh = io.open(path, "r")
  if not fh then self:error("wfs.setup: can't open " .. path) return end
  local txt = fh:read("a")
  fh:close()
  local spec, defsrc
  local ok, res = pcall(function()
    spec = json_decode(txt)
    local S = build_setup(spec)
    defsrc = default_sources(spec, S)
    return config_messages(S)
  end)
  if not ok then self:error("wfs.setup: " .. path .. ": " .. tostring(res)) return end
  if self.text then
    pd.send(self.text, "clear", {})
    for _, msg in ipairs(res) do
      msg[#msg + 1] = ";"  -- addline (binbuf_restore) turns the symbol ";" into the end of the line
      pd.send(self.text, "addline", msg)
    end
    self:outlet(1, "bang", {})
  else
    for _, msg in ipairs(res) do
      local sel = table.remove(msg, 1)
      self:outlet(1, sel, msg)
    end
  end
  -- start positions of the sources: [r wfs-defsrc] in the main patch (if there is none, the dummy receiver of initialize takes it)
  for i, p in ipairs(defsrc) do pd.send("wfs-defsrc", "src", { i - 1, "pos", p[1], p[2], p[3] }) end
end
