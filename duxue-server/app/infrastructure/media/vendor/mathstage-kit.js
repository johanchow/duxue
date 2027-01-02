/* Duxue MathStage v4 StageKit Core: natural world coordinates (y-up), visual defaults, undef/fault guard, compute/draw runner. */
(function (global) {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var COLORS = Object.freeze({
    primary: '#4f46e5',
    known: '#2563eb',
    unknown: '#dc2626',
    auxiliary: '#64748b',
    accent: '#0ea5e9',
    success: '#16a34a',
    warning: '#d97706',
    danger: '#dc2626',
    water: '#38bdf8',
    ink: '#0f172a',
    muted: '#64748b',
    surface: '#ffffff',
    grid: '#e2e8f0',
  });

  function reportFault(message) {
    if (!Array.isArray(global.__MATHSTAGE_KIT_FAULTS__)) {
      global.__MATHSTAGE_KIT_FAULTS__ = [];
    }
    global.__MATHSTAGE_KIT_FAULTS__.push(String(message));
  }

  function undef(reason) {
    return Object.freeze({ __dxKind: 'undefined', reason: String(reason || '未定义') });
  }

  function pending(label) {
    return Object.freeze({ __dxKind: 'pending', label: String(label || '待测量') });
  }

  function isUndef(v) { return Boolean(v && typeof v === 'object' && v.__dxKind === 'undefined'); }
  function isPending(v) { return Boolean(v && typeof v === 'object' && v.__dxKind === 'pending'); }

  function formatValue(val, opts) {
    var o = opts || {};
    var key = o.key || 'value';
    if (isUndef(val)) return '未定义';
    if (isPending(val)) return val.label;
    if (typeof val === 'number') {
      if (!Number.isFinite(val)) {
        reportFault(key + ' 出现非有限数值 (' + String(val) + ')');
        return '计算异常';
      }
      if (typeof o.digits === 'number') return val.toFixed(o.digits);
      return Number.isInteger(val) ? String(val) : String(Number(val.toFixed(3)));
    }
    if (typeof val === 'string') return val;
    if (val === null || val === undefined) return '—';
    reportFault(key + ' 返回非法值类型');
    return '计算异常';
  }

  function auditNumericTree(obj, prefix, depth) {
    if (depth > 4 || obj === null || obj === undefined) return;
    if (typeof obj === 'number') {
      if (!Number.isFinite(obj)) reportFault((prefix || 'derived') + ' 出现非有限数值 (' + String(obj) + ')');
      return;
    }
    if (typeof obj !== 'object' || isUndef(obj) || isPending(obj)) return;
    if (Array.isArray(obj)) {
      for (var i = 0; i < Math.min(obj.length, 64); i++) auditNumericTree(obj[i], prefix + '[' + i + ']', depth + 1);
      return;
    }
    Object.keys(obj).forEach(function (k) {
      auditNumericTree(obj[k], prefix ? (prefix + '.' + k) : k, depth + 1);
    });
  }

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function createWorld(opts) {
    var container = typeof opts.container === 'string' ? document.querySelector(opts.container) : opts.container;
    if (!container) throw new Error('StageKit world container not found');
    var width = opts.width || 720;
    var height = opts.height || 420;
    var margin = Object.assign({ top: 24, right: 24, bottom: 28, left: 32 }, opts.margin || {});
    var xMin = opts.xRange[0], xMax = opts.xRange[1];
    var yMin = opts.yRange[0], yMax = opts.yRange[1];
    var plotW = width - margin.left - margin.right;
    var plotH = height - margin.top - margin.bottom;

    var svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
    svg.style.display = 'block';
    svg.style.width = '100%';
    svg.style.height = 'auto';
    svg.setAttribute('role', 'img');
    if (opts.ariaLabel) svg.setAttribute('aria-label', opts.ariaLabel);
    container.innerHTML = '';
    container.appendChild(svg);

    var defs = document.createElementNS(SVG_NS, 'defs');
    var marker = document.createElementNS(SVG_NS, 'marker');
    marker.setAttribute('id', 'dx-kit-arrow');
    marker.setAttribute('viewBox', '0 0 10 10');
    marker.setAttribute('refX', '8');
    marker.setAttribute('refY', '5');
    marker.setAttribute('markerWidth', '6');
    marker.setAttribute('markerHeight', '6');
    marker.setAttribute('orient', 'auto-start-reverse');
    var mpath = document.createElementNS(SVG_NS, 'path');
    mpath.setAttribute('d', 'M 0 1 L 10 5 L 0 9 z');
    mpath.setAttribute('fill', 'context-stroke');
    marker.appendChild(mpath);
    defs.appendChild(marker);
    svg.appendChild(defs);

    var layer = document.createElementNS(SVG_NS, 'g');
    layer.setAttribute('data-dx-world-layer', '1');
    svg.appendChild(layer);

    // Deterministic world (x right, y UP) -> SVG pixel (x right, y DOWN) mapping.
    function toPxX(wx) { return margin.left + ((wx - xMin) / (xMax - xMin)) * plotW; }
    function toPxY(wy) { return margin.top + ((yMax - wy) / (yMax - yMin)) * plotH; }
    function toPx(wx, wy) { return { x: toPxX(wx), y: toPxY(wy) }; }
    function toWorldX(px) { return xMin + ((px - margin.left) / plotW) * (xMax - xMin); }
    function toWorldY(py) { return yMax - ((py - margin.top) / plotH) * (yMax - yMin); }
    function toWorld(px, py) {
      if (px && typeof px === 'object') return { x: toWorldX(px.x), y: toWorldY(px.y) };
      return { x: toWorldX(px), y: toWorldY(py) };
    }
    function scaleX(dw) { return (dw / (xMax - xMin)) * plotW; }
    function scaleY(dh) { return (dh / (yMax - yMin)) * plotH; }

    var ATTR_ALIAS = {
      strokeWidth: 'stroke-width',
      dash: 'stroke-dasharray',
      strokeDasharray: 'stroke-dasharray',
      fontSize: 'font-size',
      fontWeight: 'font-weight',
      textAnchor: 'text-anchor',
      fillOpacity: 'fill-opacity',
      strokeOpacity: 'stroke-opacity',
      strokeLinecap: 'stroke-linecap',
      strokeLinejoin: 'stroke-linejoin',
    };

    function _isPt(v) {
      return Array.isArray(v) || (v !== null && typeof v === 'object' && 'x' in v && 'y' in v);
    }

    function add(tag, attrs, parent) {
      var node = document.createElementNS(SVG_NS, tag);
      if (attrs) {
        Object.keys(attrs).forEach(function (k) {
          if (attrs[k] !== undefined && attrs[k] !== null) {
            node.setAttribute(ATTR_ALIAS[k] || k, String(attrs[k]));
          }
        });
      }
      (parent || layer).appendChild(node);
      return node;
    }

    function clear() {
      while (layer.firstChild) layer.removeChild(layer.firstChild);
    }

    function rect(wx, wyBottom, w, h, attrs, parent) {
      var pTop = toPx(wx, wyBottom + h);
      return add('rect', Object.assign({
        x: pTop.x.toFixed(1),
        y: pTop.y.toFixed(1),
        width: Math.max(0, scaleX(w)).toFixed(1),
        height: Math.max(0, scaleY(h)).toFixed(1),
      }, attrs || {}), parent);
    }

    function line(x1, y1, x2, y2, attrs, parent) {
      if (_isPt(x1) && _isPt(y1)) {
        var p1 = _xy(x1), p2 = _xy(y1);
        parent = y2;
        attrs = x2;
        x1 = p1[0]; y1 = p1[1]; x2 = p2[0]; y2 = p2[1];
      }
      var a = toPx(x1, y1), b = toPx(x2, y2);
      return add('line', Object.assign({
        x1: a.x.toFixed(1), y1: a.y.toFixed(1),
        x2: b.x.toFixed(1), y2: b.y.toFixed(1),
      }, attrs || {}), parent);
    }

    function label(wx, wy, text, optsLabel, parent) {
      if (_isPt(wx)) {
        var lp = _xy(wx);
        parent = optsLabel;
        optsLabel = text;
        text = wy;
        wx = lp[0]; wy = lp[1];
      }
      var o = optsLabel || {};
      var p = toPx(wx, wy);
      var pad = 10;
      var x = clamp(p.x + (o.dx || 0), pad, width - pad);
      var y = clamp(p.y + (o.dy || 0), 16, height - 8);
      var node = add('text', {
        x: x.toFixed(1),
        y: y.toFixed(1),
        fill: o.fill || COLORS.ink,
        'font-size': o.fontSize || 13,
        'font-weight': o.bold ? '700' : '500',
        'text-anchor': o.anchor || 'middle',
      }, parent);
      node.textContent = String(text);
      return node;
    }

    function arrow(x1, y1, x2, y2, optsArrow, parent) {
      if (_isPt(x1) && _isPt(y1)) {
        var ap1 = _xy(x1), ap2 = _xy(y1);
        parent = y2;
        optsArrow = x2;
        x1 = ap1[0]; y1 = ap1[1]; x2 = ap2[0]; y2 = ap2[1];
      }
      var o = optsArrow || {};
      var strokeColor = o.color || o.stroke || COLORS.primary;
      var node = line(x1, y1, x2, y2, {
        stroke: strokeColor,
        'stroke-width': o.strokeWidth || o.width || 3,
        'stroke-dasharray': o.dash || o.strokeDasharray,
        'marker-end': 'url(#dx-kit-arrow)',
      }, parent);
      if (o.label) {
        label((x1 + x2) / 2, (y1 + y2) / 2, o.label, {
          fill: strokeColor,
          dx: o.labelDx || 14,
          dy: o.labelDy || -4,
          anchor: o.anchor || 'start',
          bold: true,
          fontSize: 12,
        }, parent);
      }
      return node;
    }

    function axes(optsAxes, parent) {
      var o = optsAxes || {};
      var stepX = o.stepX || (o.step && o.step.x) || 1;
      var stepY = o.stepY || (o.step && o.step.y) || 1;
      for (var gx = Math.ceil(xMin / stepX) * stepX; gx <= xMax; gx += stepX) {
        line(gx, yMin, gx, yMax, { stroke: COLORS.grid, 'stroke-width': 1 }, parent);
      }
      for (var gy = Math.ceil(yMin / stepY) * stepY; gy <= yMax; gy += stepY) {
        line(xMin, gy, xMax, gy, { stroke: COLORS.grid, 'stroke-width': 1 }, parent);
      }
      if (yMin <= 0 && yMax >= 0) {
        arrow(xMin, 0, xMax, 0, { color: COLORS.muted, width: 1.5 }, parent);
        label(xMax, 0, o.xLabel || 'x', { dx: -10, dy: -8, anchor: 'end', fill: COLORS.muted }, parent);
      }
      if (xMin <= 0 && xMax >= 0) {
        arrow(0, yMin, 0, yMax, { color: COLORS.muted, width: 1.5 }, parent);
        label(0, yMax, o.yLabel || 'y', { dx: 12, dy: 12, anchor: 'start', fill: COLORS.muted }, parent);
      }
    }

    function curve(fnOrPts, optsCurve, parent) {
      var o = optsCurve || {};
      var segs = [];
      var cur = [];
      function pushWorldPt(wx, wy) {
        if (typeof wx === 'number' && typeof wy === 'number' && Number.isFinite(wx) && Number.isFinite(wy) && wy >= yMin - (yMax - yMin) && wy <= yMax + (yMax - yMin)) {
          var p = toPx(wx, wy);
          cur.push((cur.length ? 'L' : 'M') + p.x.toFixed(1) + ',' + p.y.toFixed(1));
        } else if (cur.length) {
          segs.push(cur.join(' '));
          cur = [];
        }
      }
      if (Array.isArray(fnOrPts)) {
        for (var j = 0; j < fnOrPts.length; j++) {
          var pt = fnOrPts[j];
          if (Array.isArray(pt) && pt.length >= 2) {
            pushWorldPt(Number(pt[0]), Number(pt[1]));
          } else if (pt && typeof pt === 'object') {
            pushWorldPt(Number(pt.x), Number(pt.y));
          } else if (cur.length) {
            segs.push(cur.join(' '));
            cur = [];
          }
        }
      } else if (typeof fnOrPts === 'function') {
        var samples = o.samples || 160;
        for (var i = 0; i <= samples; i++) {
          var wx = xMin + (i / samples) * (xMax - xMin);
          pushWorldPt(wx, fnOrPts(wx));
        }
      }
      if (cur.length) segs.push(cur.join(' '));
      return add('path', {
        d: segs.join(' '),
        fill: 'none',
        stroke: o.color || o.stroke || COLORS.primary,
        'stroke-width': o.strokeWidth || o.width || 2.8,
        'stroke-dasharray': o.dash || (o.dashed ? '6 4' : undefined),
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
      }, parent);
    }

    function point(wx, wy, optsPt, parent) {
      if (_isPt(wx)) {
        var pp = _xy(wx);
        parent = optsPt;
        optsPt = wy;
        wx = pp[0]; wy = pp[1];
      }
      var o = optsPt || {};
      var p = toPx(wx, wy);
      var g = add('g', o.draggable ? { 'data-draggable': 'true', id: o.id, style: 'cursor:grab;' } : { id: o.id }, parent);
      if (o.draggable) {
        // Enlarged invisible touch target (>= 36x36px) decoupled from visible radius.
        add('circle', { cx: p.x.toFixed(1), cy: p.y.toFixed(1), r: 18, fill: 'transparent' }, g);
      }
      add('circle', {
        cx: p.x.toFixed(1), cy: p.y.toFixed(1),
        r: o.r || 6,
        fill: o.fill || COLORS.primary,
        stroke: '#fff',
        'stroke-width': 2,
      }, g);
      if (o.label) {
        label(wx, wy, o.label, { dy: -(o.r || 6) - 8, fill: o.fill || COLORS.ink, bold: true, fontSize: 12 }, g);
      }
      return g;
    }

    function polygon(pts, attrs) {
      var list = Array.isArray(pts) ? pts : [];
      var d = list.map(function (pt) {
        var xy = Array.isArray(pt) ? pt : [pt.x, pt.y];
        var px = toPx(xy[0], xy[1]);
        return px.x.toFixed(2) + ',' + px.y.toFixed(2);
      }).join(' ');
      return add('polygon', Object.assign({ points: d }, attrs || {}));
    }

    function bindDrag(targetEl, onMove) {
      var dragging = false;
      targetEl.style.touchAction = 'none';
      targetEl.addEventListener('pointerdown', function (e) {
        dragging = true;
        try { targetEl.setPointerCapture(e.pointerId); } catch (_) {}
        e.preventDefault();
      });
      targetEl.addEventListener('pointermove', function (e) {
        if (!dragging) return;
        var rectBox = svg.getBoundingClientRect();
        if (!rectBox.width || !rectBox.height) return;
        var px = ((e.clientX - rectBox.left) / rectBox.width) * width;
        var py = ((e.clientY - rectBox.top) / rectBox.height) * height;
        onMove(toWorld(px, py));
      });
      function end(e) {
        if (!dragging) return;
        dragging = false;
        try { targetEl.releasePointerCapture(e.pointerId); } catch (_) {}
      }
      targetEl.addEventListener('pointerup', end);
      targetEl.addEventListener('pointercancel', end);
    }

    return {
      svg: svg,
      layer: layer,
      width: width,
      height: height,
      xRange: [xMin, xMax],
      yRange: [yMin, yMax],
      toPx: toPx,
      toPxX: toPxX,
      toPxY: toPxY,
      toWorld: toWorld,
      scaleX: scaleX,
      scaleY: scaleY,
      clear: clear,
      add: add,
      rect: rect,
      line: line,
      arrow: arrow,
      label: label,
      axes: axes,
      curve: curve,
      point: point,
      polygon: polygon,
      bindDrag: bindDrag,
    };
  }

  function run(spec) {
    global.__MATHSTAGE_KIT_FAULTS__ = [];
    var initial = JSON.parse(JSON.stringify(spec.initialState || {}));
    var state = JSON.parse(JSON.stringify(initial));
    var shell = spec.shell;

    function dispatch(action) {
      try {
        if (action && action.type === 'reset_all') {
          state = JSON.parse(JSON.stringify(initial));
        } else if (typeof spec.update === 'function') {
          var prevVal = action && action.type === 'set' && action.key ? state[action.key] : undefined;
          var next = spec.update(state, action, initial);
          if (next && typeof next === 'object') {
            state = next;
          }
          if (
            action &&
            action.type === 'set' &&
            action.key &&
            Object.prototype.hasOwnProperty.call(initial, action.key) &&
            state[action.key] === prevVal &&
            action.value !== prevVal
          ) {
            state = Object.assign({}, state);
            state[action.key] = action.value;
          }
        } else if (action && action.type === 'set' && action.key) {
          state = Object.assign({}, state);
          state[action.key] = action.value;
        } else if (action && action.type === 'preset' && action.value && typeof action.value === 'object') {
          state = Object.assign({}, state, action.value);
        }
        renderFrame();
      } catch (err) {
        reportFault('update 异常: ' + (err && err.message ? err.message : String(err)));
      }
    }

    function renderFrame() {
      var derived;
      try {
        derived = spec.compute(state);
      } catch (err) {
        reportFault('compute 异常: ' + (err && err.message ? err.message : String(err)));
        return;
      }
      auditNumericTree(derived, 'derived', 0);
      if (shell && typeof shell.render === 'function') {
        shell.render(state, derived);
      }
      if (typeof spec.draw === 'function') {
        try {
          spec.draw(state, derived, dispatch);
        } catch (err) {
          reportFault('draw 异常: ' + (err && err.message ? err.message : String(err)));
        }
      }
    }

    if (shell && typeof shell.setActionHandler === 'function') {
      shell.setActionHandler(dispatch);
    }
    renderFrame();
    return {
      dispatch: dispatch,
      getState: function () { return JSON.parse(JSON.stringify(state)); },
    };
  }

  function timeline(opts) {
    var o = opts || {};
    var duration = Math.max(200, Number(o.duration || 2200));
    var rate = Number(o.rate || 1);
    var events = Array.isArray(o.events) ? o.events.slice() : [];
    var onFrame = typeof o.onFrame === 'function' ? o.onFrame : function () {};
    var onStateChange = typeof o.onStateChange === 'function' ? o.onStateChange : function () {};
    var progress = 0;
    var playing = false;
    var rafId = null;
    var pauseTimer = null;
    var lastTs = 0;
    var triggered = Object.create(null);

    function findEvent(p) {
      for (var i = 0; i < events.length; i++) {
        if (Math.abs(p - Number(events[i].at)) <= 0.035) return events[i];
      }
      return null;
    }

    function notify() {
      onStateChange({ playing: playing, progress: progress, rate: rate, activeEvent: findEvent(progress) });
    }

    function stopTimers() {
      if (rafId !== null) {
        try { cancelAnimationFrame(rafId); } catch (_) {}
        rafId = null;
      }
      if (pauseTimer !== null) {
        clearTimeout(pauseTimer);
        pauseTimer = null;
      }
    }

    function renderAt(p) {
      progress = clamp(Number(p) || 0, 0, 1);
      try {
        onFrame(progress, findEvent(progress));
      } catch (err) {
        reportFault('timeline.onFrame 异常: ' + (err && err.message ? err.message : String(err)));
      }
      notify();
    }

    function tick(ts) {
      if (!playing) return;
      if (!lastTs) lastTs = ts;
      var dt = Math.max(0, Math.min(100, ts - lastTs));
      lastTs = ts;
      var prev = progress;
      var next = clamp(prev + (dt * rate) / duration, 0, 1);
      // Pause briefly at key physical/teaching events on first pass.
      for (var i = 0; i < events.length; i++) {
        var ev = events[i];
        var at = Number(ev.at);
        var key = String(i) + ':' + at;
        if (!triggered[key] && ev.pauseMs && prev < at && next >= at) {
          triggered[key] = true;
          renderAt(at);
          pauseTimer = setTimeout(function () {
            pauseTimer = null;
            if (!playing) return;
            lastTs = 0;
            rafId = requestAnimationFrame(tick);
          }, Math.min(1200, Number(ev.pauseMs)));
          return;
        }
      }
      renderAt(next);
      if (next >= 1) {
        playing = false;
        stopTimers();
        notify();
        return;
      }
      rafId = requestAnimationFrame(tick);
    }

    function play() {
      if (playing) return;
      if (progress >= 1) {
        progress = 0;
        triggered = Object.create(null);
      }
      playing = true;
      lastTs = 0;
      notify();
      rafId = requestAnimationFrame(tick);
    }

    function pause() {
      if (!playing) return;
      playing = false;
      stopTimers();
      notify();
    }

    function replay() {
      pause();
      triggered = Object.create(null);
      renderAt(0);
      play();
    }

    function seek(p) {
      pause();
      renderAt(p);
    }

    function setRate(r) {
      rate = clamp(Number(r) || 1, 0.25, 3);
      notify();
    }

    var handle = {
      play: play,
      pause: pause,
      toggle: function () { if (playing) pause(); else play(); },
      replay: replay,
      seek: seek,
      setRate: setRate,
      isPlaying: function () { return playing; },
      getProgress: function () { return progress; },
      getEvents: function () { return events.map(function (e) { return { at: Number(e.at), label: String(e.label || '') }; }); },
    };
    global.__MATHSTAGE_TIMELINE__ = handle;
    renderAt(0);
    return handle;
  }

  function _xy(p) {
    return Array.isArray(p) ? [Number(p[0]), Number(p[1])] : [Number(p.x), Number(p.y)];
  }

  function lerp(a, b, t) {
    return Number(a) + (Number(b) - Number(a)) * Number(t);
  }

  function midpoint(a, b) {
    var p1 = _xy(a), p2 = _xy(b);
    return [(p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2];
  }

  function rotatePoint(pt, center, angleRad) {
    var p = _xy(pt), c = _xy(center);
    var cosA = Math.cos(angleRad), sinA = Math.sin(angleRad);
    var dx = p[0] - c[0], dy = p[1] - c[1];
    return [c[0] + dx * cosA - dy * sinA, c[1] + dx * sinA + dy * cosA];
  }

  function rotatePoints(pts, center, angleRad) {
    return (Array.isArray(pts) ? pts : []).map(function (pt) {
      return rotatePoint(pt, center, angleRad);
    });
  }

  function reflectPoint(pt, lineA, lineB) {
    var p = _xy(pt), a = _xy(lineA), b = _xy(lineB);
    var ux = b[0] - a[0], uy = b[1] - a[1];
    var len2 = ux * ux + uy * uy;
    if (len2 < 1e-12) return [p[0], p[1]];
    var t = ((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) / len2;
    var fx = a[0] + t * ux, fy = a[1] + t * uy;
    return [2 * fx - p[0], 2 * fy - p[1]];
  }

  function reflectPoints(pts, lineA, lineB) {
    return (Array.isArray(pts) ? pts : []).map(function (pt) {
      return reflectPoint(pt, lineA, lineB);
    });
  }

  function translatePoints(pts, dx, dy) {
    var ox = Number(dx) || 0, oy = Number(dy) || 0;
    return (Array.isArray(pts) ? pts : []).map(function (pt) {
      var p = _xy(pt);
      return [p[0] + ox, p[1] + oy];
    });
  }

  function orderCCW(pts) {
    var arr = (Array.isArray(pts) ? pts : []).map(_xy);
    if (arr.length <= 2) return arr;
    var cx = 0, cy = 0;
    for (var i = 0; i < arr.length; i++) { cx += arr[i][0]; cy += arr[i][1]; }
    cx /= arr.length; cy /= arr.length;
    return arr.slice().sort(function (p1, p2) {
      return Math.atan2(p1[1] - cy, p1[0] - cx) - Math.atan2(p2[1] - cy, p2[0] - cx);
    });
  }

  function polygonArea(pts) {
    var arr = (Array.isArray(pts) ? pts : []).map(_xy);
    if (arr.length < 3) return 0;
    var sum = 0;
    for (var i = 0; i < arr.length; i++) {
      var j = (i + 1) % arr.length;
      sum += arr[i][0] * arr[j][1] - arr[j][0] * arr[i][1];
    }
    return Math.abs(sum) * 0.5;
  }

  function vecAdd(a, b) { var p = _xy(a), q = _xy(b); return [p[0] + q[0], p[1] + q[1]]; }
  function vecSub(a, b) { var p = _xy(a), q = _xy(b); return [p[0] - q[0], p[1] - q[1]]; }
  function vecScale(v, k) { var p = _xy(v), s = Number(k); return [p[0] * s, p[1] * s]; }
  function vecLen(v) { var p = _xy(v); return Math.hypot(p[0], p[1]); }
  function vecNorm(v) {
    var p = _xy(v), l = Math.hypot(p[0], p[1]);
    return l < 1e-12 ? [0, 0] : [p[0] / l, p[1] / l];
  }

  function ellipsePoint(cx, cy, a, b, theta) {
    return [
      Number(cx) + Number(a) * Math.cos(Number(theta)),
      Number(cy) + Number(b) * Math.sin(Number(theta)),
    ];
  }

  function perpendicularBisector(a, b) {
    var p1 = _xy(a), p2 = _xy(b);
    var dx = p2[0] - p1[0], dy = p2[1] - p1[1];
    if (Math.hypot(dx, dy) < 1e-12) return null;
    var mid = [(p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2];
    var nx = -dy, ny = dx;
    var slope = Math.abs(nx) < 1e-12 ? null : ny / nx;
    return {
      mid: mid,
      p1: [mid[0] - nx, mid[1] - ny],
      p2: [mid[0] + nx, mid[1] + ny],
      slope: slope,
    };
  }

  function intersectLineEllipse(lineA, lineB, cx, cy, a, b) {
    var p1 = _xy(lineA), p2 = _xy(lineB);
    var rx = Number(a), ry = Number(b);
    if (!(rx > 0) || !(ry > 0)) return [];
    var x0 = p1[0] - Number(cx), y0 = p1[1] - Number(cy);
    var dx = p2[0] - p1[0], dy = p2[1] - p1[1];
    var A = (dx * dx) / (rx * rx) + (dy * dy) / (ry * ry);
    if (A < 1e-15) return [];
    var B = (2 * x0 * dx) / (rx * rx) + (2 * y0 * dy) / (ry * ry);
    var C = (x0 * x0) / (rx * rx) + (y0 * y0) / (ry * ry) - 1;
    var disc = B * B - 4 * A * C;
    if (disc < -1e-10) return [];
    if (Math.abs(disc) <= 1e-10) {
      var t0 = -B / (2 * A);
      return [[p1[0] + t0 * dx, p1[1] + t0 * dy]];
    }
    var s = Math.sqrt(disc);
    var t1 = (-B - s) / (2 * A);
    var t2 = (-B + s) / (2 * A);
    return [
      [p1[0] + t1 * dx, p1[1] + t1 * dy],
      [p1[0] + t2 * dx, p1[1] + t2 * dy],
    ];
  }

  function angleDeg(a, vertex, b) {
    var pa = _xy(a), pv = _xy(vertex), pb = _xy(b);
    var ux = pa[0] - pv[0], uy = pa[1] - pv[1];
    var vx = pb[0] - pv[0], vy = pb[1] - pv[1];
    var lu = Math.hypot(ux, uy), lv = Math.hypot(vx, vy);
    if (lu < 1e-12 || lv < 1e-12) return null;
    var cosTheta = clamp((ux * vx + uy * vy) / (lu * lv), -1, 1);
    return (Math.acos(cosTheta) * 180) / Math.PI;
  }

  global.MathStageKit = {
    version: 'v4-proto-4',
    COLORS: COLORS,
    undef: undef,
    pending: pending,
    isUndef: isUndef,
    isPending: isPending,
    formatValue: formatValue,
    clamp: clamp,
    lerp: lerp,
    midpoint: midpoint,
    rotatePoint: rotatePoint,
    rotatePoints: rotatePoints,
    reflectPoint: reflectPoint,
    reflectPoints: reflectPoints,
    translatePoints: translatePoints,
    orderCCW: orderCCW,
    polygonArea: polygonArea,
    vecAdd: vecAdd,
    vecSub: vecSub,
    vecScale: vecScale,
    vecLen: vecLen,
    vecNorm: vecNorm,
    ellipsePoint: ellipsePoint,
    perpendicularBisector: perpendicularBisector,
    intersectLineEllipse: intersectLineEllipse,
    angleDeg: angleDeg,
    createWorld: createWorld,
    timeline: timeline,
    run: run,
    reportFault: reportFault,
  };
})(window);
