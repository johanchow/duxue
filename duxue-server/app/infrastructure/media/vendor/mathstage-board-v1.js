/* Offline JSXGraph adapter for versioned MathStage boards. */
(function (global) {
  "use strict";

  function resolveEl(target) {
    if (typeof target === "string") return document.querySelector(target);
    return target;
  }

  function round2(v) {
    return Math.round(v * 100) / 100;
  }

  var _boardSeq = 0;

  function createBoard(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    if (!global.JXG || !global.JXG.JSXGraph) {
      throw new Error("JSXGraph runtime is not loaded");
    }
    opts = opts || {};
    if (!el.id) {
      el.id = "ms-jxg-board-" + (++_boardSeq);
    }
    var width = opts.width || 560;
    var height = opts.height || 400;
    el.style.width = "100%";
    el.style.maxWidth = width + "px";
    el.style.height = height + "px";
    el.style.border = "1px solid #e2e8f0";
    el.style.borderRadius = "12px";
    el.style.background = "#ffffff";
    el.style.touchAction = "none";

    var xRange = opts.xRange || [-6, 6];
    var yRange = opts.yRange || [-5, 5];
    var bbox = opts.boundingBox || [xRange[0], yRange[1], xRange[1], yRange[0]];

    var raw = global.JXG.JSXGraph.initBoard(el.id, {
      boundingbox: bbox,
      axis: opts.axis !== false,
      grid: opts.grid !== false,
      keepAspectRatio: opts.keepAspectRatio === true,
      showCopyright: false,
      showNavigation: opts.showNavigation === true,
      pan: { enabled: opts.pan === true },
      zoom: { enabled: opts.zoom === true, wheel: opts.zoom === true }
    });
    global.__MATHSTAGE_BOARD_COUNT__ = (global.__MATHSTAGE_BOARD_COUNT__ || 0) + 1;

    var resetItems = [];
    var updateListeners = [];

    function emitUpdates() {
      updateListeners.forEach(function (fn) { fn(api); });
    }
    raw.on("update", emitUpdates);

    function point(x, y, pOpts) {
      pOpts = pOpts || {};
      var fixed = pOpts.fixed === true;
      var attrs = {
        name: pOpts.name !== undefined ? pOpts.name : "",
        size: pOpts.size !== undefined ? pOpts.size : (fixed ? 3.5 : 5),
        fillColor: pOpts.color || (fixed ? "#334155" : "#2563eb"),
        strokeColor: "#ffffff",
        strokeWidth: 1.5,
        fixed: fixed,
        trace: pOpts.trace === true,
        snapToGrid: pOpts.snapToGrid === true,
        snapSizeX: pOpts.snapStep || 0.5,
        snapSizeY: pOpts.snapStep || 0.5,
        withLabel: pOpts.name !== undefined && pOpts.name !== ""
      };
      var pt = raw.create("point", [x, y], attrs);
      if (!fixed && typeof x === "number" && typeof y === "number") {
        var initX = x, initY = y;
        resetItems.push(function () { pt.setPosition(global.JXG.COORDS_BY_USER, [initX, initY]); });
        if (pOpts.register !== false) {
          var stepX = (bbox[2] - bbox[0]) * 0.12;
          var stepY = (bbox[1] - bbox[3]) * 0.08;
          global.MathStageReactive.registerControl({
            id: pOpts.id || ("point_" + (pOpts.name || (++_boardSeq))),
            kind: "drag_point", element: pt.rendNode,
            label: pOpts.label || ("拖动点 " + (pOpts.name || "")),
            readValue: function () { return [round2(pt.X()), round2(pt.Y())]; },
            applyTestStep: function () {
              var nx = pt.X() + stepX;
              var ny = pt.Y() + stepY;
              if (nx > bbox[2] - 0.5) nx = pt.X() - stepX;
              if (ny > bbox[1] - 0.5) ny = pt.Y() - stepY;
              pt.setPosition(global.JXG.COORDS_BY_USER, [nx, ny]);
              raw.update();
            }
          });
        }
      }
      return pt;
    }

    function glider(x, y, parentObj, gOpts) {
      gOpts = gOpts || {};
      var pt = raw.create("glider", [x, y, parentObj], {
        name: gOpts.name !== undefined ? gOpts.name : "P",
        size: gOpts.size !== undefined ? gOpts.size : 5.5,
        fillColor: gOpts.color || "#dc2626",
        strokeColor: "#ffffff",
        strokeWidth: 1.5,
        trace: gOpts.trace === true,
        withLabel: gOpts.name !== ""
      });
      var initX = x, initY = y;
      resetItems.push(function () { pt.setPosition(global.JXG.COORDS_BY_USER, [initX, initY]); });
      if (gOpts.register !== false) {
        global.MathStageReactive.registerControl({
          id: gOpts.id || ("glider_" + (gOpts.name || (++_boardSeq))),
          kind: "drag_on_path", element: pt.rendNode,
          label: gOpts.label || ("路径动点 " + (gOpts.name || "P")),
          readValue: function () { return [round2(pt.X()), round2(pt.Y())]; },
          applyTestStep: function () {
            var dx = (bbox[2] - bbox[0]) * 0.18;
            var dy = (bbox[1] - bbox[3]) * 0.14;
            var prevX = pt.X(), prevY = pt.Y();
            pt.setPosition(global.JXG.COORDS_BY_USER, [prevX + dx, prevY + dy]);
            raw.update();
            if (Math.hypot(pt.X() - prevX, pt.Y() - prevY) < 1e-3) {
              pt.setPosition(global.JXG.COORDS_BY_USER, [prevX - dx, prevY - dy]);
              raw.update();
            }
          }
        });
      }
      return pt;
    }

    function segment(p1, p2, sOpts) {
      sOpts = sOpts || {};
      return raw.create("segment", [p1, p2], {
        strokeColor: sOpts.color || "#1e3a8a",
        strokeWidth: sOpts.width || 2.2,
        dash: sOpts.dashed ? 2 : 0,
        name: sOpts.name || "",
        withLabel: Boolean(sOpts.name),
        fixed: true
      });
    }

    function line(p1, p2, lOpts) {
      lOpts = lOpts || {};
      return raw.create("line", [p1, p2], {
        strokeColor: lOpts.color || "#475569",
        strokeWidth: lOpts.width || 1.8,
        dash: lOpts.dashed ? 2 : 0,
        name: lOpts.name || "",
        withLabel: Boolean(lOpts.name),
        fixed: true
      });
    }

    function circle(center, radiusOrPt, cOpts) {
      cOpts = cOpts || {};
      return raw.create("circle", [center, radiusOrPt], {
        strokeColor: cOpts.color || "#0284c7",
        strokeWidth: cOpts.width || 2.2,
        fillColor: cOpts.fill || "rgba(14,165,233,0.05)",
        dash: cOpts.dashed ? 2 : 0,
        fixed: true
      });
    }

    function polygon(pts, polyOpts) {
      polyOpts = polyOpts || {};
      return raw.create("polygon", pts, {
        fillColor: polyOpts.fill || "#2563eb",
        fillOpacity: polyOpts.fillOpacity !== undefined ? polyOpts.fillOpacity : 0.08,
        borders: {
          strokeColor: polyOpts.color || "#1e3a8a",
          strokeWidth: polyOpts.width || 2.2
        },
        withLines: true,
        fixed: true
      });
    }

    function midpoint(p1, p2, mOpts) {
      mOpts = mOpts || {};
      return raw.create("midpoint", [p1, p2], {
        name: mOpts.name !== undefined ? mOpts.name : "M",
        size: 3.5,
        fillColor: mOpts.color || "#059669",
        strokeColor: "#ffffff",
        withLabel: mOpts.name !== ""
      });
    }

    function parallel(lineObj, pt, pOpts) {
      pOpts = pOpts || {};
      return raw.create("parallel", [lineObj, pt], {
        strokeColor: pOpts.color || "#64748b",
        strokeWidth: pOpts.width || 1.6,
        dash: pOpts.dashed !== false ? 2 : 0,
        visible: pOpts.visible !== undefined ? pOpts.visible : true
      });
    }

    function perpendicular(lineObj, pt, pOpts) {
      pOpts = pOpts || {};
      return raw.create("perpendicular", [lineObj, pt], {
        strokeColor: pOpts.color || "#dc2626",
        strokeWidth: pOpts.width || 1.6,
        dash: pOpts.dashed !== false ? 2 : 0,
        visible: pOpts.visible !== false
      });
    }

    function foot(pt, lineObj, fOpts) {
      fOpts = fOpts || {};
      var perp = raw.create("perpendicular", [lineObj, pt], { visible: false });
      var h = raw.create("intersection", [lineObj, perp, 0], {
        name: fOpts.name !== undefined ? fOpts.name : "H",
        size: 3.5,
        fillColor: fOpts.color || "#dc2626",
        strokeColor: "#ffffff",
        withLabel: fOpts.name !== ""
      });
      if (fOpts.drawSegment !== false) {
        raw.create("segment", [pt, h], {
          strokeColor: fOpts.color || "#dc2626",
          strokeWidth: 1.8,
          dash: 2
        });
      }
      return h;
    }

    function intersection(obj1, obj2, idx, iOpts) {
      iOpts = iOpts || {};
      return raw.create("intersection", [obj1, obj2, idx || 0], {
        name: iOpts.name || "",
        size: 4,
        fillColor: iOpts.color || "#7c3aed",
        strokeColor: "#ffffff",
        withLabel: Boolean(iOpts.name)
      });
    }

    function angle(p1, p2, p3, aOpts) {
      aOpts = aOpts || {};
      return raw.create("angle", [p1, p2, p3], {
        radius: aOpts.radius || 0.7,
        fillColor: aOpts.color || "#f59e0b",
        fillOpacity: 0.2,
        strokeColor: aOpts.color || "#d97706",
        name: aOpts.name !== undefined ? aOpts.name : ""
      });
    }

    function functionGraph(fn, fOpts) {
      fOpts = fOpts || {};
      var domain = fOpts.domain || [bbox[0], bbox[2]];
      return raw.create("functiongraph", [fn, domain[0], domain[1]], {
        strokeColor: fOpts.color || "#2563eb",
        strokeWidth: fOpts.width || 2.5,
        dash: fOpts.dashed ? 2 : 0,
        name: fOpts.name || "",
        withLabel: Boolean(fOpts.name)
      });
    }

    function boardSlider(p1, p2, range, sOpts) {
      sOpts = sOpts || {};
      var sl = raw.create("slider", [p1, p2, range], {
        name: sOpts.name || "a",
        snapWidth: sOpts.step || 0.1,
        baseline: { strokeColor: "#94a3b8" },
        highline: { strokeColor: "#2563eb" },
        fillColor: "#2563eb"
      });
      var initVal = range[1];
      resetItems.push(function () { sl.setValue(initVal); });
      if (sOpts.register !== false) {
        global.MathStageReactive.registerControl({
          id: sOpts.id || ("board_slider_" + (sOpts.name || (++_boardSeq))),
          kind: "slider", element: sl.rendNode,
          label: sOpts.label || ("画布滑块 " + (sOpts.name || "")),
          readValue: function () { return round2(sl.Value()); },
          applyTestStep: function () {
            var cur = sl.Value();
            var targetVal = range[0] + (range[2] - range[0]) * 0.7;
            if (Math.abs(targetVal - cur) < (sOpts.step || 0.1)) {
              targetVal = range[0] + (range[2] - range[0]) * 0.3;
            }
            sl.setValue(targetVal);
            raw.update();
          }
        });
      }
      return sl;
    }

    function text(x, y, content, tOpts) {
      tOpts = tOpts || {};
      return raw.create("text", [x, y, content], {
        fontSize: tOpts.fontSize || 13,
        strokeColor: tOpts.color || "#0f172a",
        fixed: tOpts.fixed !== false
      });
    }

    function reset() {
      raw.suspendUpdate();
      resetItems.forEach(function (fn) { fn(); });
      raw.unsuspendUpdate();
      raw.clearTraces();
      raw.update();
    }

    if (global.MathStageReactive && typeof global.MathStageReactive.onResetAll === "function") {
      global.MathStageReactive.onResetAll(reset);
    }

    var api = {
      raw: raw,
      point: point,
      glider: glider,
      segment: segment,
      line: line,
      circle: circle,
      polygon: polygon,
      midpoint: midpoint,
      parallel: parallel,
      perpendicular: perpendicular,
      foot: foot,
      intersection: intersection,
      angle: angle,
      functionGraph: functionGraph,
      slider: boardSlider,
      text: text,
      update: function () { raw.update(); },
      reset: reset,
      onUpdate: function (fn) {
        if (typeof fn === "function") {
          updateListeners.push(fn);
          fn(api);
        }
      }
    };
    return api;
  }

  /* ---------- Declarative GeoGebra-style Scene Compiler & Player ---------- */
  var _MATH_FUNCS = {
    abs: Math.abs,
    sqrt: Math.sqrt,
    sin: Math.sin,
    cos: Math.cos,
    tan: Math.tan,
    asin: Math.asin,
    acos: Math.acos,
    atan: Math.atan,
    atan2: Math.atan2,
    min: Math.min,
    max: Math.max,
    round: Math.round,
    floor: Math.floor,
    ceil: Math.ceil,
    pow: Math.pow,
    hypot: Math.hypot,
    log: Math.log,
    exp: Math.exp,
    sign: Math.sign || function (x) { return x > 0 ? 1 : (x < 0 ? -1 : 0); },
    dist: function (a, b, c, d) {
      if (arguments.length === 2 && a && b && typeof a.X === "function" && typeof b.X === "function") {
        return Math.hypot(a.X() - b.X(), a.Y() - b.Y());
      }
      if (arguments.length === 4) {
        return Math.hypot(Number(a) - Number(c), Number(b) - Number(d));
      }
      return 0;
    }
  };

  function tokenizeExpr(src) {
    var tokens = [];
    var i = 0;
    var n = src.length;
    while (i < n) {
      var ch = src[i];
      if (ch === " " || ch === "\t" || ch === "\n" || ch === "\r") {
        i++;
        continue;
      }
      if (ch === "\"" || ch === "'") {
        var q = ch;
        i++;
        var strVal = "";
        while (i < n && src[i] !== q) {
          if (src[i] === "\\" && i + 1 < n) {
            i++;
            strVal += src[i++];
          } else {
            strVal += src[i++];
          }
        }
        if (i >= n) throw new Error("Unterminated string literal in expression");
        i++;
        tokens.push({ t: "str", v: strVal });
        continue;
      }
      if ((ch >= "0" && ch <= "9") || (ch === "." && i + 1 < n && src[i + 1] >= "0" && src[i + 1] <= "9")) {
        var start = i;
        while (i < n && ((src[i] >= "0" && src[i] <= "9") || src[i] === ".")) i++;
        if (i < n && (src[i] === "e" || src[i] === "E")) {
          i++;
          if (i < n && (src[i] === "+" || src[i] === "-")) i++;
          while (i < n && src[i] >= "0" && src[i] <= "9") i++;
        }
        tokens.push({ t: "num", v: parseFloat(src.slice(start, i)) });
        continue;
      }
      if ((ch >= "a" && ch <= "z") || (ch >= "A" && ch <= "Z") || ch === "_") {
        var s = i;
        while (i < n && ((src[i] >= "a" && src[i] <= "z") || (src[i] >= "A" && src[i] <= "Z") || (src[i] >= "0" && src[i] <= "9") || src[i] === "_")) i++;
        tokens.push({ t: "id", v: src.slice(s, i) });
        continue;
      }
      var two = src.slice(i, i + 2);
      if (two === "<=" || two === ">=" || two === "==" || two === "!=" || two === "&&" || two === "||") {
        tokens.push({ t: "op", v: two });
        i += 2;
        continue;
      }
      if ("+-*/%^<>!().,?:".indexOf(ch) >= 0) {
        tokens.push({ t: ch === "(" || ch === ")" || ch === "," || ch === "." || ch === "?" || ch === ":" ? ch : "op", v: ch });
        i++;
        continue;
      }
      throw new Error("Unsupported expression token: " + ch);
    }
    tokens.push({ t: "eof", v: "" });
    return tokens;
  }

  function compileExpr(expr) {
    if (typeof expr === "number" || typeof expr === "boolean") {
      return function () { return expr; };
    }
    var tokens = tokenizeExpr(String(expr));
    var pos = 0;
    function peek() { return tokens[pos]; }
    function next() { return tokens[pos++]; }

    function parseTernary() {
      var cond = parseOr();
      if (peek().t === "?") {
        next();
        var tBranch = parseTernary();
        if (next().t !== ":") throw new Error("Expected ':' in ternary expression");
        var fBranch = parseTernary();
        return function (ctx) { return cond(ctx) ? tBranch(ctx) : fBranch(ctx); };
      }
      return cond;
    }

    function parseOr() {
      var left = parseAnd();
      while (peek().t === "op" && peek().v === "||") {
        next();
        var right = parseAnd();
        left = (function (l, r) { return function (ctx) { return Boolean(l(ctx)) || Boolean(r(ctx)); }; })(left, right);
      }
      return left;
    }

    function parseAnd() {
      var left = parseEquality();
      while (peek().t === "op" && peek().v === "&&") {
        next();
        var right = parseEquality();
        left = (function (l, r) { return function (ctx) { return Boolean(l(ctx)) && Boolean(r(ctx)); }; })(left, right);
      }
      return left;
    }

    function parseEquality() {
      var left = parseRel();
      while (peek().t === "op" && (peek().v === "==" || peek().v === "!=")) {
        var op = next().v;
        var right = parseRel();
        left = (function (l, r, o) {
          return function (ctx) { return o === "==" ? l(ctx) == r(ctx) : l(ctx) != r(ctx); };
        })(left, right, op);
      }
      return left;
    }

    function parseRel() {
      var left = parseAdd();
      while (peek().t === "op" && (peek().v === "<" || peek().v === "<=" || peek().v === ">" || peek().v === ">=")) {
        var op = next().v;
        var right = parseAdd();
        left = (function (l, r, o) {
          return function (ctx) {
            var a = Number(l(ctx)), b = Number(r(ctx));
            if (o === "<") return a < b;
            if (o === "<=") return a <= b;
            if (o === ">") return a > b;
            return a >= b;
          };
        })(left, right, op);
      }
      return left;
    }

    function parseAdd() {
      var left = parseMul();
      while (peek().t === "op" && (peek().v === "+" || peek().v === "-")) {
        var op = next().v;
        var right = parseMul();
        left = (function (l, r, o) {
          return function (ctx) { return o === "+" ? Number(l(ctx)) + Number(r(ctx)) : Number(l(ctx)) - Number(r(ctx)); };
        })(left, right, op);
      }
      return left;
    }

    function parseMul() {
      var left = parseUnary();
      while (peek().t === "op" && (peek().v === "*" || peek().v === "/" || peek().v === "%")) {
        var op = next().v;
        var right = parseUnary();
        left = (function (l, r, o) {
          return function (ctx) {
            var a = Number(l(ctx)), b = Number(r(ctx));
            if (o === "*") return a * b;
            if (o === "/") return b === 0 ? NaN : a / b;
            return b === 0 ? NaN : a % b;
          };
        })(left, right, op);
      }
      return left;
    }

    function parseUnary() {
      if (peek().t === "op" && (peek().v === "-" || peek().v === "+" || peek().v === "!")) {
        var op = next().v;
        var arg = parseUnary();
        return function (ctx) {
          if (op === "-") return -Number(arg(ctx));
          if (op === "!") return !arg(ctx);
          return Number(arg(ctx));
        };
      }
      return parsePow();
    }

    function parsePow() {
      var base = parsePrimary();
      if (peek().t === "op" && peek().v === "^") {
        next();
        var exp = parseUnary();
        return function (ctx) { return Math.pow(Number(base(ctx)), Number(exp(ctx))); };
      }
      return base;
    }

    function parsePrimary() {
      var tok = peek();
      if (tok.t === "num" || tok.t === "str") {
        next();
        return function () { return tok.v; };
      }
      if (tok.t === "(") {
        next();
        var inner = parseTernary();
        if (next().t !== ")") throw new Error("Unclosed '(' in expression");
        return inner;
      }
      if (tok.t === "id") {
        next();
        var name = tok.v;
        if (name === "true") return function () { return true; };
        if (name === "false") return function () { return false; };
        if (name === "PI") return function () { return Math.PI; };
        if (name === "E") return function () { return Math.E; };
        if (peek().t === "(") {
          next();
          var args = [];
          if (peek().t !== ")") {
            args.push(parseTernary());
            while (peek().t === ",") {
              next();
              args.push(parseTernary());
            }
          }
          if (next().t !== ")") throw new Error("Unclosed function call: " + name);
          var fn = _MATH_FUNCS[name];
          if (!fn) throw new Error("Unknown math function: " + name);
          return function (ctx) {
            var vals = args.map(function (a) { return a(ctx); });
            return fn.apply(null, vals);
          };
        }
        if (peek().t === ".") {
          next();
          var propTok = next();
          if (propTok.t !== "id") throw new Error("Expected property name after '.'");
          var prop = propTok.v;
          return function (ctx) {
            var obj = ctx.objects && ctx.objects[name];
            if (!obj) return 0;
            if (prop === "x" || prop === "X") return typeof obj.X === "function" ? obj.X() : 0;
            if (prop === "y" || prop === "Y") return typeof obj.Y === "function" ? obj.Y() : 0;
            if (prop === "length" || prop === "L") return typeof obj.L === "function" ? obj.L() : 0;
            if (prop === "area" || prop === "Area") return typeof obj.Area === "function" ? obj.Area() : 0;
            if (prop === "value" || prop === "Value") return typeof obj.Value === "function" ? obj.Value() : 0;
            return 0;
          };
        }
        return function (ctx) {
          if (ctx.vars && Object.prototype.hasOwnProperty.call(ctx.vars, name)) return ctx.vars[name];
          if (ctx.store) {
            var v = ctx.store.get(name);
            if (v !== undefined) return v;
          }
          if (ctx.objects && Object.prototype.hasOwnProperty.call(ctx.objects, name)) return ctx.objects[name];
          return 0;
        };
      }
      throw new Error("Unexpected token in expression: " + tok.v);
    }

    var fn = parseTernary();
    if (peek().t !== "eof") {
      throw new Error("Unexpected trailing token: " + peek().v);
    }
    return fn;
  }

  function ensureSceneStyles() {
    if (typeof document === "undefined" || !document.head) return;
    if (document.getElementById("ms-scene-styles")) return;
    var style = document.createElement("style");
    style.id = "ms-scene-styles";
    style.textContent = [
      ".ms-scene{font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Segoe UI',sans-serif;color:#0f172a;background:#f8fafc;border-radius:16px;padding:16px;box-sizing:border-box;max-width:980px;margin:0 auto;}",
      ".ms-scene-head{margin-bottom:12px;}",
      ".ms-scene-title{margin:0;font-size:20px;font-weight:700;color:#0f172a;line-height:1.35;}",
      ".ms-scene-sub{margin:4px 0 0;font-size:13px;color:#475569;line-height:1.5;}",
      ".ms-scene-formula{margin-top:8px;padding:8px 12px;background:#eff6ff;border:1px solid #bfdbfe;border-radius:10px;font-size:15px;color:#1e3a8a;}",
      ".ms-scene-narration{margin-bottom:12px;padding:10px 14px;background:#ffffff;border:1px solid #e2e8f0;border-left:4px solid #2563eb;border-radius:10px;font-size:14px;line-height:1.6;color:#1e293b;}",
      ".ms-scene-narration-title{font-weight:700;color:#1d4ed8;margin-right:8px;}",
      ".ms-scene-grid{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(240px,1fr);gap:14px;align-items:start;}",
      "@media (max-width:760px){.ms-scene-grid{grid-template-columns:1fr;}}",
      ".ms-scene-stage-wrap{position:relative;}",
      ".ms-scene-side{display:flex;flex-direction:column;gap:10px;}",
      ".ms-scene-readouts{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;}",
      ".ms-readout-card{background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:8px 10px;}",
      ".ms-readout-label{font-size:12px;color:#64748b;margin-bottom:2px;}",
      ".ms-readout-val{font-size:16px;font-weight:700;color:#0f172a;font-variant-numeric:tabular-nums;}",
      ".ms-scene-controls{display:flex;flex-direction:column;gap:8px;}",
      ".ms-scene-dest-layer{position:absolute;inset:0;pointer-events:none;z-index:5;}",
      ".ms-scene-dest{position:absolute;transform:translate(-50%,-50%);padding:2px 6px;border-radius:999px;background:rgba(37,99,235,0.12);border:1px dashed #2563eb;color:#1d4ed8;font-size:11px;font-weight:600;white-space:nowrap;}"
    ].join("");
    document.head.appendChild(style);
  }

  function formatNumber(val, precision) {
    var num = Number(val);
    if (!isFinite(num)) return "--";
    var p = precision !== undefined ? precision : 1;
    var factor = Math.pow(10, p);
    var rounded = Math.round(num * factor) / factor;
    if (Object.is ? Object.is(rounded, -0) : rounded === 0) rounded = 0;
    return p > 0 ? rounded.toFixed(p).replace(/\.0+$/, "").replace(/(\.\d*[1-9])0+$/, "$1") : String(Math.round(rounded));
  }

  function mountSpec(target, spec) {
    var root = resolveEl(target);
    if (!root) return null;
    if (!spec || typeof spec !== "object") {
      throw new Error("MathStageBoard.mountSpec requires a scene spec object");
    }
    var R = global.MathStageReactive;
    if (!R) throw new Error("MathStageReactive runtime is not loaded");
    ensureSceneStyles();

    var steps = Array.isArray(spec.steps) ? spec.steps : [];
    var initialState = {};
    var params = spec.params || {};
    Object.keys(params).forEach(function (k) {
      var def = params[k];
      initialState[k] = (def && typeof def === "object" && def.init !== undefined) ? def.init : def;
    });
    if (steps.length > 0 && initialState.step === undefined) {
      initialState.step = 0;
    }
    var store = R.createStore(initialState);

    root.innerHTML = "";
    var shell = document.createElement("div");
    shell.className = "ms-scene";

    if (spec.title || spec.subtitle || spec.formula) {
      var head = document.createElement("div");
      head.className = "ms-scene-head";
      if (spec.title) {
        var h2 = document.createElement("h2");
        h2.className = "ms-scene-title";
        h2.textContent = spec.title;
        head.appendChild(h2);
      }
      if (spec.subtitle) {
        var sub = document.createElement("p");
        sub.className = "ms-scene-sub";
        sub.textContent = spec.subtitle;
        head.appendChild(sub);
      }
      if (spec.formula) {
        var fBox = document.createElement("div");
        fBox.className = "ms-scene-formula";
        fBox.textContent = spec.formula;
        head.appendChild(fBox);
      }
      shell.appendChild(head);
    }

    var narrationEl = null;
    if (steps.length > 0) {
      narrationEl = document.createElement("div");
      narrationEl.className = "ms-scene-narration";
      narrationEl.id = spec.narrationId || "step_narration";
      shell.appendChild(narrationEl);
    }

    var grid = document.createElement("div");
    grid.className = "ms-scene-grid";
    var stageWrap = document.createElement("div");
    stageWrap.className = "ms-scene-stage-wrap";
    var boardHost = document.createElement("div");
    boardHost.id = (spec.board && spec.board.id) || ("ms-scene-board-" + (++_boardSeq));
    stageWrap.appendChild(boardHost);
    var destLayer = document.createElement("div");
    destLayer.className = "ms-scene-dest-layer";
    stageWrap.appendChild(destLayer);

    var side = document.createElement("div");
    side.className = "ms-scene-side";
    var readoutsWrap = document.createElement("div");
    readoutsWrap.className = "ms-scene-readouts";
    var controlsWrap = document.createElement("div");
    controlsWrap.className = "ms-scene-controls";
    side.appendChild(readoutsWrap);
    side.appendChild(controlsWrap);
    grid.appendChild(stageWrap);
    grid.appendChild(side);
    shell.appendChild(grid);
    root.appendChild(shell);

    var boardOpts = spec.board || {};
    var board = createBoard(boardHost, {
      xRange: boardOpts.xRange || [-6, 6],
      yRange: boardOpts.yRange || [-5, 5],
      keepAspectRatio: boardOpts.keepAspectRatio !== false,
      axis: boardOpts.axis !== false,
      grid: boardOpts.grid !== false,
      width: boardOpts.width || 560,
      height: boardOpts.height || 400
    });

    var objects = {};
    function makeCtx(extraVars) {
      return { store: store, objects: objects, vars: extraVars || null };
    }
    function evalCompiled(fn, extraVars) {
      return fn(makeCtx(extraVars));
    }
    function coordVal(v) {
      if (typeof v === "number") return v;
      var fn = compileExpr(v);
      return function () { return Number(evalCompiled(fn)); };
    }
    function visFn(expr) {
      if (expr === undefined || expr === null || expr === "") return true;
      if (typeof expr === "boolean") return expr;
      var fn = compileExpr(expr);
      return function () { return Boolean(evalCompiled(fn)); };
    }
    function resolveRef(ref) {
      if (typeof ref === "string") {
        if (!Object.prototype.hasOwnProperty.call(objects, ref)) {
          throw new Error("Unknown scene object reference: " + ref);
        }
        return objects[ref];
      }
      if (Array.isArray(ref) && ref.length === 2) {
        return board.raw.create("point", [coordVal(ref[0]), coordVal(ref[1])], {
          visible: false,
          fixed: true,
          withLabel: false
        });
      }
      throw new Error("Invalid scene object reference: " + String(ref));
    }
    function renderTemplate(tpl) {
      var str = String(tpl || "");
      return str.replace(/\{\{([^}]+)\}\}/g, function (_, inner) {
        var parts = inner.split("|");
        var val = evalCompiled(compileExpr(parts[0].trim()));
        if (typeof val === "number") {
          var prec = parts[1] !== undefined ? parseInt(parts[1].trim(), 10) : 1;
          return formatNumber(val, isNaN(prec) ? 1 : prec);
        }
        return String(val);
      });
    }

    var objSpecs = Array.isArray(spec.objects) ? spec.objects : [];
    var objMeta = [];
    objSpecs.forEach(function (obj) {
      var id = obj.id;
      var type = obj.type;
      var vis = visFn(obj.visibleWhen);
      var strokeCol = obj.color || obj.strokeColor;
      var fillCol = obj.fill || obj.fillColor;
      var strokeW = obj.width !== undefined ? obj.width : obj.strokeWidth;
      var isDashed = obj.dashed !== undefined ? Boolean(obj.dashed) : Boolean(obj.dash);
      var created = null;

      if (type === "point") {
        var wantsDrag = obj.fixed === false || Boolean(obj.control_id);
        var isDynamic = !wantsDrag && (typeof obj.x === "string" || typeof obj.y === "string");
        var isFixed = obj.fixed === true || isDynamic;
        if (isDynamic) {
          created = board.raw.create("point", [coordVal(obj.x), coordVal(obj.y)], {
            name: obj.name !== undefined ? obj.name : "",
            size: obj.size !== undefined ? obj.size : 3.5,
            fillColor: strokeCol || fillCol || "#334155",
            strokeColor: "#ffffff",
            strokeWidth: 1.5,
            fixed: true,
            trace: obj.trace === true,
            withLabel: obj.name !== undefined && obj.name !== "",
            visible: vis
          });
        } else {
          var initX = typeof obj.x === "number" ? obj.x : Number(evalCompiled(compileExpr(obj.x)));
          var initY = typeof obj.y === "number" ? obj.y : Number(evalCompiled(compileExpr(obj.y)));
          created = board.point(initX, initY, {
            id: obj.control_id || id,
            name: obj.name !== undefined ? obj.name : "",
            label: obj.label,
            fixed: isFixed,
            color: strokeCol || fillCol,
            size: obj.size,
            trace: obj.trace,
            snapToGrid: obj.snapToGrid,
            snapStep: obj.snapStep,
            register: obj.register
          });
          if (vis !== true) created.setAttribute({ visible: vis });
        }
      } else if (type === "glider") {
        var parentObj = resolveRef(obj.on);
        created = board.glider(Number(obj.x || 0), Number(obj.y || 0), parentObj, {
          id: obj.control_id || id,
          name: obj.name !== undefined ? obj.name : "P",
          label: obj.label,
          color: strokeCol || fillCol,
          size: obj.size,
          trace: obj.trace,
          register: obj.register
        });
        if (vis !== true) created.setAttribute({ visible: vis });
      } else if (type === "segment") {
        created = board.raw.create("segment", [resolveRef(obj.from), resolveRef(obj.to)], {
          strokeColor: strokeCol || "#1e3a8a",
          strokeWidth: strokeW || 2.2,
          dash: isDashed ? 2 : 0,
          name: obj.name || "",
          withLabel: Boolean(obj.name),
          fixed: true,
          visible: vis
        });
      } else if (type === "line") {
        created = board.raw.create("line", [resolveRef(obj.p1), resolveRef(obj.p2)], {
          strokeColor: strokeCol || "#475569",
          strokeWidth: strokeW || 1.8,
          dash: isDashed ? 2 : 0,
          name: obj.name || "",
          withLabel: Boolean(obj.name),
          fixed: true,
          visible: vis
        });
      } else if (type === "parallel") {
        created = board.raw.create("parallel", [resolveRef(obj.line), resolveRef(obj.through)], {
          strokeColor: strokeCol || "#64748b",
          strokeWidth: strokeW || 1.6,
          dash: (obj.dashed === false || obj.dash === 0) ? 0 : 2,
          fixed: true,
          visible: vis
        });
      } else if (type === "perpendicular") {
        created = board.raw.create("perpendicular", [resolveRef(obj.line), resolveRef(obj.through)], {
          strokeColor: strokeCol || "#dc2626",
          strokeWidth: strokeW || 1.6,
          dash: (obj.dashed === false || obj.dash === 0) ? 0 : 2,
          fixed: true,
          visible: vis
        });
      } else if (type === "foot") {
        var ptObj = resolveRef(obj.from);
        var lineObj = resolveRef(obj.to);
        var perp = board.raw.create("perpendicular", [lineObj, ptObj], { visible: false });
        created = board.raw.create("intersection", [lineObj, perp, 0], {
          name: obj.name !== undefined ? obj.name : "H",
          size: 3.5,
          fillColor: strokeCol || "#dc2626",
          strokeColor: "#ffffff",
          withLabel: obj.name !== "",
          visible: vis
        });
        if (obj.drawSegment !== false) {
          board.raw.create("segment", [ptObj, created], {
            strokeColor: strokeCol || "#dc2626",
            strokeWidth: 1.8,
            dash: 2,
            fixed: true,
            visible: vis
          });
        }
      } else if (type === "midpoint") {
        created = board.raw.create("midpoint", [resolveRef(obj.p1), resolveRef(obj.p2)], {
          name: obj.name !== undefined ? obj.name : "M",
          size: 3.5,
          fillColor: strokeCol || "#059669",
          strokeColor: "#ffffff",
          withLabel: obj.name !== "",
          visible: vis
        });
      } else if (type === "intersection") {
        created = board.raw.create("intersection", [resolveRef(obj.obj1), resolveRef(obj.obj2), obj.index || 0], {
          name: obj.name || "",
          size: 4,
          fillColor: strokeCol || "#7c3aed",
          strokeColor: "#ffffff",
          withLabel: Boolean(obj.name),
          visible: vis
        });
      } else if (type === "circle") {
        var rad = typeof obj.radius === "string" && Object.prototype.hasOwnProperty.call(objects, obj.radius)
          ? objects[obj.radius]
          : coordVal(obj.radius);
        created = board.raw.create("circle", [resolveRef(obj.center), rad], {
          strokeColor: strokeCol || "#0284c7",
          strokeWidth: strokeW || 2.2,
          fillColor: fillCol || "rgba(14,165,233,0.05)",
          dash: isDashed ? 2 : 0,
          fixed: true,
          visible: vis
        });
      } else if (type === "polygon") {
        var verts = (obj.vertices || []).map(resolveRef);
        created = board.raw.create("polygon", verts, {
          fillColor: fillCol || "#2563eb",
          fillOpacity: obj.fillOpacity !== undefined ? obj.fillOpacity : 0.12,
          borders: {
            strokeColor: strokeCol || "#1e3a8a",
            strokeWidth: strokeW || 2.2,
            visible: vis
          },
          withLines: true,
          fixed: true,
          visible: vis
        });
      } else if (type === "angle") {
        created = board.raw.create("angle", [resolveRef(obj.p1), resolveRef(obj.p2), resolveRef(obj.p3)], {
          radius: obj.radius || 0.7,
          fillColor: fillCol || strokeCol || "#f59e0b",
          fillOpacity: 0.2,
          strokeColor: strokeCol || "#d97706",
          name: obj.name !== undefined ? obj.name : "",
          visible: vis
        });
      } else if (type === "function") {
        var fnCompiled = compileExpr(obj.expr);
        var dom = obj.domain || (boardOpts.xRange || [-6, 6]);
        created = board.raw.create("functiongraph", [function (xVal) {
          return Number(evalCompiled(fnCompiled, { x: xVal }));
        }, dom[0], dom[1]], {
          strokeColor: strokeCol || "#2563eb",
          strokeWidth: strokeW || 2.5,
          dash: isDashed ? 2 : 0,
          name: obj.name || "",
          withLabel: Boolean(obj.name),
          visible: vis
        });
      } else if (type === "text") {
        var tpl = obj.template !== undefined ? obj.template : obj.text;
        created = board.raw.create("text", [coordVal(obj.x), coordVal(obj.y), function () { return renderTemplate(tpl); }], {
          fontSize: obj.fontSize || 13,
          strokeColor: strokeCol || "#0f172a",
          fixed: true,
          visible: vis
        });
      } else {
        throw new Error("Unsupported scene object type: " + type);
      }

      if (id && created) {
        objects[id] = created;
        objMeta.push({ id: id, spec: obj, el: created });
      }
    });

    // Build readouts
    var readoutNodes = [];
    var readouts = Array.isArray(spec.readouts) ? spec.readouts : [];
    readouts.forEach(function (rd) {
      var card = document.createElement("div");
      card.className = "ms-readout-card";
      if (rd.label) {
        var lbl = document.createElement("div");
        lbl.className = "ms-readout-label";
        lbl.textContent = rd.label;
        card.appendChild(lbl);
      }
      var valEl = document.createElement("div");
      valEl.className = "ms-readout-val";
      if (rd.id) valEl.id = rd.id;
      card.appendChild(valEl);
      readoutsWrap.appendChild(card);
      var inferredAreaOf = rd.areaOf || null;
      if (!inferredAreaOf && typeof rd.expr === "string") {
        var am = rd.expr.trim().match(/^([A-Za-z_][A-Za-z0-9_]*)\.(?:area|Area)$/);
        if (am) inferredAreaOf = am[1];
      }
      readoutNodes.push({
        id: rd.id || "",
        el: valEl,
        exprFn: rd.expr !== undefined ? compileExpr(rd.expr) : null,
        template: rd.template,
        unit: rd.unit || "",
        precision: rd.precision !== undefined ? rd.precision : 1,
        areaOf: inferredAreaOf,
        lastValue: null
      });
    });

    // Build controls
    var controls = Array.isArray(spec.controls) ? spec.controls.slice() : [];
    var hasStepper = controls.some(function (c) { return c.kind === "stepper"; });
    if (steps.length > 0 && !hasStepper) {
      controls.unshift({
        id: spec.stepperId || "scene_stepper",
        kind: "stepper",
        param: "step",
        label: "演示步骤",
        min: 0,
        max: steps.length - 1,
        labels: steps.map(function (s) { return s.title || ""; })
      });
    }
    var hasReset = controls.some(function (c) { return c.kind === "reset_all"; });
    if (!hasReset && spec.showReset !== false) {
      controls.push({
        id: spec.resetId || "scene_reset",
        kind: "reset_all",
        label: spec.resetLabel || "重置"
      });
    }

    controls.forEach(function (ctrl) {
      var slot = document.createElement("div");
      controlsWrap.appendChild(slot);
      var k = ctrl.kind;
      if (k === "slider") {
        var pDef = params[ctrl.param] || {};
        R.slider(slot, store, ctrl.param, {
          id: ctrl.id,
          label: ctrl.label || ctrl.param,
          min: ctrl.min !== undefined ? ctrl.min : (pDef.min !== undefined ? pDef.min : 0),
          max: ctrl.max !== undefined ? ctrl.max : (pDef.max !== undefined ? pDef.max : 10),
          step: ctrl.step !== undefined ? ctrl.step : (pDef.step !== undefined ? pDef.step : 0.5),
          unit: ctrl.unit || "",
          snapPoints: ctrl.snapPoints || [],
          outputSelector: ctrl.outputSelector || ("#" + boardHost.id)
        });
      } else if (k === "toggle") {
        R.toggle(slot, store, ctrl.param, { id: ctrl.id, label: ctrl.label || ctrl.param });
      } else if (k === "stepper") {
        R.stepper(slot, store, ctrl.param || "step", {
          id: ctrl.id,
          label: ctrl.label || "步骤",
          min: ctrl.min !== undefined ? ctrl.min : 0,
          max: ctrl.max !== undefined ? ctrl.max : Math.max(0, steps.length - 1),
          labels: ctrl.labels || steps.map(function (s) { return s.title || ""; })
        });
      } else if (k === "playback") {
        R.playback(slot, store, ctrl.param, {
          id: ctrl.id,
          label: ctrl.label || "播放",
          min: ctrl.min !== undefined ? ctrl.min : 0,
          max: ctrl.max !== undefined ? ctrl.max : 10,
          step: ctrl.step !== undefined ? ctrl.step : 0.2,
          intervalMs: ctrl.intervalMs
        });
      } else if (k === "preset_state") {
        R.presetButtons(slot, store, ctrl.presets || [], { id: ctrl.id, label: ctrl.label });
      } else if (k === "reset_all") {
        R.resetButton(slot, store, { id: ctrl.id, label: ctrl.label || "重置" });
      }
    });

    // Optional visible destination markers for drag_point / drag_on_path
    var destNodes = [];
    (Array.isArray(spec.destinations) ? spec.destinations : []).forEach(function (d) {
      var marker = document.createElement("div");
      marker.className = "ms-scene-dest";
      if (d.id) marker.id = d.id;
      marker.textContent = d.label || d.id || "目标";
      destLayer.appendChild(marker);
      destNodes.push({
        el: marker,
        xFn: compileExpr(d.x),
        yFn: compileExpr(d.y)
      });
    });

    function positionDestinations() {
      if (!destNodes.length) return;
      destNodes.forEach(function (d) {
        var ux = Number(evalCompiled(d.xFn));
        var uy = Number(evalCompiled(d.yFn));
        var coords = new global.JXG.Coords(global.JXG.COORDS_BY_USER, [ux, uy], board.raw);
        d.el.style.left = coords.scrCoords[1] + "px";
        d.el.style.top = coords.scrCoords[2] + "px";
      });
    }

    var updatingReadouts = false;
    function syncReadouts() {
      if (updatingReadouts) return;
      updatingReadouts = true;
      try {
        if (narrationEl && steps.length > 0) {
          var idx = Math.max(0, Math.min(steps.length - 1, Number(store.get("step") || 0)));
          var st = steps[idx] || {};
          narrationEl.innerHTML = "";
          if (st.title) {
            var sp = document.createElement("span");
            sp.className = "ms-scene-narration-title";
            sp.textContent = "第 " + idx + " 步 · " + st.title;
            narrationEl.appendChild(sp);
          }
          narrationEl.appendChild(document.createTextNode(st.narration || ""));
        }
        readoutNodes.forEach(function (rd) {
          if (rd.template) {
            rd.el.textContent = renderTemplate(rd.template);
            var numMatch = rd.el.textContent.match(/-?\d+(?:\.\d+)?/);
            rd.lastValue = numMatch ? Number(numMatch[0]) : null;
          } else if (rd.exprFn) {
            var v = evalCompiled(rd.exprFn);
            rd.lastValue = (typeof v === "number" && isFinite(v)) ? v : null;
            rd.el.textContent = (typeof v === "number" ? formatNumber(v, rd.precision) : String(v)) + rd.unit;
          }
        });
        positionDestinations();
      } finally {
        updatingReadouts = false;
      }
    }

    function _lineEndpoints(el) {
      if (Array.isArray(el.stdform) && el.stdform.length >= 3) {
        var c = el.stdform[0], a = el.stdform[1], b = el.stdform[2];
        if (isFinite(c) && isFinite(a) && isFinite(b)) {
          if (Math.abs(b) >= Math.abs(a) && Math.abs(b) > 1e-9) {
            return [[0, -c / b], [1, -(a + c) / b]];
          }
          if (Math.abs(a) > 1e-9) {
            return [[-c / a, 0], [-(b + c) / a, 1]];
          }
        }
      }
      if (el.point1 && el.point2 && typeof el.point1.X === "function" && typeof el.point2.X === "function") {
        var x1 = el.point1.X(), y1 = el.point1.Y();
        var x2 = el.point2.X(), y2 = el.point2.Y();
        if (isFinite(x1) && isFinite(y1) && isFinite(x2) && isFinite(y2) && Math.hypot(x2 - x1, y2 - y1) > 1e-6) {
          return [[x1, y1], [x2, y2]];
        }
      }
      return null;
    }

    function readSceneState() {
      var points = {};
      var lines = {};
      var polygons = {};
      var gliders = [];
      var feet = [];
      var hasFunctions = false;
      objMeta.forEach(function (item) {
        var el = item.el;
        var st = item.spec;
        if (st.type === "function") hasFunctions = true;
        var vis = typeof el.getAttribute === "function" ? Boolean(el.getAttribute("visible")) : true;
        if (st.type === "point" || st.type === "glider" || st.type === "foot" || st.type === "midpoint" || st.type === "intersection") {
          var px = typeof el.X === "function" ? el.X() : NaN;
          var py = typeof el.Y === "function" ? el.Y() : NaN;
          points[item.id] = { x: px, y: py, visible: vis, type: st.type };
          if (st.type === "glider") {
            gliders.push({ id: item.id, control_id: st.control_id || item.id, on: st.on, x: px, y: py, visible: vis });
          } else if (st.type === "foot") {
            feet.push({ id: item.id, from: st.from, to: st.to, x: px, y: py, visible: vis });
          }
        } else if (st.type === "segment" || st.type === "line" || st.type === "parallel" || st.type === "perpendicular") {
          var ends = _lineEndpoints(el);
          if (ends) {
            lines[item.id] = { p1: ends[0], p2: ends[1], visible: vis, type: st.type };
          }
        } else if (st.type === "polygon" && Array.isArray(el.vertices)) {
          var vs = [];
          for (var vi = 0; vi < el.vertices.length; vi++) {
            var vtx = el.vertices[vi];
            if (vtx && typeof vtx.X === "function") vs.push([vtx.X(), vtx.Y()]);
          }
          if (vs.length > 1) {
            var first = vs[0], last = vs[vs.length - 1];
            if (Math.hypot(first[0] - last[0], first[1] - last[1]) < 1e-6) vs.pop();
          }
          polygons[item.id] = { vertices: vs, visible: vis };
        }
      });
      var rMap = {};
      readoutNodes.forEach(function (rd) {
        if (rd.id) {
          rMap[rd.id] = { text: (rd.el.textContent || "").trim(), value: rd.lastValue, areaOf: rd.areaOf };
        }
      });
      return {
        points: points,
        lines: lines,
        polygons: polygons,
        gliders: gliders,
        feet: feet,
        hasFunctions: hasFunctions,
        readouts: rMap,
        params: store.snapshot()
      };
    }

    global.__MATHSTAGE_SCENE_STATE__ = readSceneState;

    store.subscribe(function () {
      board.update();
      syncReadouts();
    });
    board.onUpdate(syncReadouts);

    return {
      board: board,
      store: store,
      objects: objects,
      readState: readSceneState,
      update: function () { board.update(); syncReadouts(); }
    };
  }

  global.MathStageBoard = Object.freeze({
    create: createBoard,
    mountSpec: mountSpec
  });
})(typeof window !== "undefined" ? window : globalThis);
