/* MathStage Geometry & Function Primitives (offline, zero-dependency, deterministic K-12 layout) */
(function (global) {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";

  function resolveEl(target) {
    if (typeof target === "string") return document.querySelector(target);
    return target;
  }

  function svgEl(tag, attrs, text) {
    var el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (attrs[k] !== undefined && attrs[k] !== null) {
          el.setAttribute(k, String(attrs[k]));
        }
      });
    }
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function round2(v) {
    return Math.round(v * 100) / 100;
  }

  function evalNamedFunction(spec, x) {
    if (typeof spec.fn === "function") return spec.fn(x);
    var kind = String(spec.type || "linear").toLowerCase();
    if (kind === "linear") {
      return (spec.k !== undefined ? spec.k : 1) * x + (spec.b || 0);
    }
    if (kind === "quadratic") {
      var a = spec.a !== undefined ? spec.a : 1;
      var b = spec.b || 0;
      var c = spec.c || 0;
      return a * x * x + b * x + c;
    }
    if (kind === "inverse") {
      if (Math.abs(x) < 1e-6) return NaN;
      return (spec.k !== undefined ? spec.k : 1) / x;
    }
    if (kind === "sin") {
      var amp = spec.a !== undefined ? spec.a : 1;
      var w = spec.w !== undefined ? spec.w : 1;
      var phi = spec.phi || 0;
      return amp * Math.sin(w * x + phi) + (spec.c || 0);
    }
    if (kind === "cos") {
      var amp2 = spec.a !== undefined ? spec.a : 1;
      var w2 = spec.w !== undefined ? spec.w : 1;
      var phi2 = spec.phi || 0;
      return amp2 * Math.cos(w2 * x + phi2) + (spec.c || 0);
    }
    return NaN;
  }

  function coordPlane(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var width = opts.width || 560;
    var height = opts.height || 400;
    var pad = 42;
    var xMin = opts.xRange ? opts.xRange[0] : -6;
    var xMax = opts.xRange ? opts.xRange[1] : 6;
    var yMin = opts.yRange ? opts.yRange[0] : -5;
    var yMax = opts.yRange ? opts.yRange[1] : 5;
    var gridStep = opts.gridStep || 1;

    function toX(x) {
      return pad + ((x - xMin) / (xMax - xMin)) * (width - 2 * pad);
    }
    function toY(y) {
      return height - pad - ((y - yMin) / (yMax - yMin)) * (height - 2 * pad);
    }

    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      style: "max-width:" + width + "px;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;display:block;"
    });

    // Grid
    if (opts.grid !== false) {
      var gx = Math.ceil(xMin / gridStep) * gridStep;
      for (; gx <= xMax + 1e-9; gx += gridStep) {
        svg.appendChild(svgEl("line", {
          x1: toX(gx), y1: pad, x2: toX(gx), y2: height - pad,
          stroke: "#e2e8f0", "stroke-width": 1
        }));
      }
      var gy = Math.ceil(yMin / gridStep) * gridStep;
      for (; gy <= yMax + 1e-9; gy += gridStep) {
        svg.appendChild(svgEl("line", {
          x1: pad, y1: toY(gy), x2: width - pad, y2: toY(gy),
          stroke: "#e2e8f0", "stroke-width": 1
        }));
      }
    }

    // Axes
    var axisY = yMin <= 0 && yMax >= 0 ? toY(0) : height - pad;
    var axisX = xMin <= 0 && xMax >= 0 ? toX(0) : pad;
    svg.appendChild(svgEl("line", { x1: pad - 6, y1: axisY, x2: width - pad + 10, y2: axisY, stroke: "#1e293b", "stroke-width": 2 }));
    svg.appendChild(svgEl("polygon", {
      points: (width - pad + 14) + "," + axisY + " " + (width - pad + 5) + "," + (axisY - 4) + " " + (width - pad + 5) + "," + (axisY + 4),
      fill: "#1e293b"
    }));
    svg.appendChild(svgEl("text", { x: width - pad + 16, y: axisY + 4, "font-size": 13, "font-weight": 700, fill: "#1e293b" }, "x"));

    svg.appendChild(svgEl("line", { x1: axisX, y1: height - pad + 6, x2: axisX, y2: pad - 10, stroke: "#1e293b", "stroke-width": 2 }));
    svg.appendChild(svgEl("polygon", {
      points: axisX + "," + (pad - 14) + " " + (axisX - 4) + "," + (pad - 5) + " " + (axisX + 4) + "," + (pad - 5),
      fill: "#1e293b"
    }));
    svg.appendChild(svgEl("text", { x: axisX + 8, y: pad - 8, "font-size": 13, "font-weight": 700, fill: "#1e293b" }, "y"));

    // Axis ticks
    for (var tx = Math.ceil(xMin / gridStep) * gridStep; tx <= xMax + 1e-9; tx += gridStep) {
      if (Math.abs(tx) < 1e-9) continue;
      svg.appendChild(svgEl("text", {
        x: toX(tx), y: axisY + 15, "text-anchor": "middle", "font-size": 11, fill: "#64748b"
      }, round2(tx)));
    }
    for (var ty = Math.ceil(yMin / gridStep) * gridStep; ty <= yMax + 1e-9; ty += gridStep) {
      if (Math.abs(ty) < 1e-9) continue;
      svg.appendChild(svgEl("text", {
        x: axisX - 8, y: toY(ty) + 4, "text-anchor": "end", "font-size": 11, fill: "#64748b"
      }, round2(ty)));
    }

    // Functions
    var palette = ["#2563eb", "#dc2626", "#059669", "#7c3aed", "#d97706"];
    var evaluated = [];
    (opts.functions || []).forEach(function (spec, idx) {
      var color = spec.color || palette[idx % palette.length];
      var samples = 240;
      var dParts = [];
      var penDown = false;
      var sampleList = [];
      for (var i = 0; i <= samples; i++) {
        var x = xMin + (i / samples) * (xMax - xMin);
        var y = evalNamedFunction(spec, x);
        if (!isFinite(y) || y < yMin - 2 || y > yMax + 2) {
          penDown = false;
          continue;
        }
        var px = toX(x);
        var py = toY(y);
        dParts.push((penDown ? "L" : "M") + round2(px) + " " + round2(py));
        penDown = true;
        if (i % 60 === 0) sampleList.push({ x: round2(x), y: round2(y) });
      }
      if (dParts.length > 0) {
        svg.appendChild(svgEl("path", {
          d: dParts.join(" "), fill: "none", stroke: color, "stroke-width": 2.5,
          "stroke-dasharray": spec.dashed ? "6 4" : undefined
        }));
      }
      if (spec.label) {
        svg.appendChild(svgEl("text", {
          x: pad + 10, y: pad + 16 + idx * 18, "font-size": 12, "font-weight": 700, fill: color
        }, spec.label));
      }
      evaluated.push({ label: spec.label || ("f" + (idx + 1)), samples: sampleList });
    });

    // Segments
    (opts.segments || []).forEach(function (seg) {
      svg.appendChild(svgEl("line", {
        x1: toX(seg.from[0]), y1: toY(seg.from[1]),
        x2: toX(seg.to[0]), y2: toY(seg.to[1]),
        stroke: seg.color || "#0f766e", "stroke-width": seg.width || 2,
        "stroke-dasharray": seg.dashed ? "5 4" : undefined
      }));
    });

    // Points
    var pointCoords = [];
    (opts.points || []).forEach(function (pt) {
      var px = toX(pt.x);
      var py = toY(pt.y);
      var color = pt.color || "#dc2626";
      svg.appendChild(svgEl("circle", { cx: px, cy: py, r: 4.5, fill: color, stroke: "#fff", "stroke-width": 1.5 }));
      var text = pt.label || ("(" + round2(pt.x) + ", " + round2(pt.y) + ")");
      svg.appendChild(svgEl("text", {
        x: px + 8, y: py - 8, "font-size": 12, "font-weight": 700, fill: color
      }, text));
      pointCoords.push({ label: text, x: round2(pt.x), y: round2(pt.y) });
    });

    el.innerHTML = "";
    el.appendChild(svg);
    return { bounds: { xMin: xMin, xMax: xMax, yMin: yMin, yMax: yMax }, pointCoords: pointCoords, evaluated: evaluated };
  }

  function dist(p1, p2) {
    return Math.hypot(p1[0] - p2[0], p1[1] - p2[1]);
  }

  function triangle(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var A = opts.A || [0, 0];
    var B = opts.B || [6, 0];
    var C = opts.C || [2, 4];
    var labels = opts.labels || ["A", "B", "C"];
    var width = opts.width || 480;
    var height = opts.height || 340;
    var pad = 54;

    var ab = dist(A, B);
    var bc = dist(B, C);
    var ca = dist(C, A);
    var angleA = Math.acos(Math.max(-1, Math.min(1, (ab * ab + ca * ca - bc * bc) / (2 * ab * ca)))) * 180 / Math.PI;
    var angleB = Math.acos(Math.max(-1, Math.min(1, (ab * ab + bc * bc - ca * ca) / (2 * ab * bc)))) * 180 / Math.PI;
    var angleC = 180 - angleA - angleB;
    var area = Math.abs((B[0] - A[0]) * (C[1] - A[1]) - (C[0] - A[0]) * (B[1] - A[1])) / 2;
    var centroid = [(A[0] + B[0] + C[0]) / 3, (A[1] + B[1] + C[1]) / 3];

    var xs = [A[0], B[0], C[0]];
    var ys = [A[1], B[1], C[1]];
    var minX = Math.min.apply(null, xs), maxX = Math.max.apply(null, xs);
    var minY = Math.min.apply(null, ys), maxY = Math.max.apply(null, ys);
    var span = Math.max(maxX - minX, maxY - minY, 1);
    var scale = Math.min(width - 2 * pad, height - 2 * pad) / span;
    var cxOff = (width - (maxX - minX) * scale) / 2;
    var cyOff = (height - (maxY - minY) * scale) / 2;

    function map(p) {
      return [cxOff + (p[0] - minX) * scale, height - cyOff - (p[1] - minY) * scale];
    }

    var pA = map(A), pB = map(B), pC = map(C);
    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      style: "max-width:" + width + "px;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;display:block;"
    });

    svg.appendChild(svgEl("polygon", {
      points: pA.join(",") + " " + pB.join(",") + " " + pC.join(","),
      fill: "rgba(37,99,235,0.08)", stroke: "#1e3a8a", "stroke-width": 2.5
    }));

    // Optional altitude from C to AB
    if (opts.showAltitude) {
      var dx = B[0] - A[0], dy = B[1] - A[1];
      var t = ((C[0] - A[0]) * dx + (C[1] - A[1]) * dy) / (dx * dx + dy * dy || 1);
      var H = [A[0] + t * dx, A[1] + t * dy];
      var pH = map(H);
      svg.appendChild(svgEl("line", {
        x1: pC[0], y1: pC[1], x2: pH[0], y2: pH[1],
        stroke: "#dc2626", "stroke-width": 1.8, "stroke-dasharray": "5 4"
      }));
      svg.appendChild(svgEl("circle", { cx: pH[0], cy: pH[1], r: 3.5, fill: "#dc2626" }));
      svg.appendChild(svgEl("text", { x: pH[0] + 6, y: pH[1] + 15, "font-size": 12, "font-weight": 700, fill: "#dc2626" }, "H"));
    }

    // Optional median from C to midpoint of AB
    if (opts.showMedian) {
      var M = [(A[0] + B[0]) / 2, (A[1] + B[1]) / 2];
      var pM = map(M);
      svg.appendChild(svgEl("line", {
        x1: pC[0], y1: pC[1], x2: pM[0], y2: pM[1],
        stroke: "#059669", "stroke-width": 1.8, "stroke-dasharray": "6 3"
      }));
      svg.appendChild(svgEl("circle", { cx: pM[0], cy: pM[1], r: 3.5, fill: "#059669" }));
      svg.appendChild(svgEl("text", { x: pM[0] + 6, y: pM[1] + 15, "font-size": 12, "font-weight": 700, fill: "#059669" }, "M"));
    }

    // Vertex labels
    var pts = [pA, pB, pC];
    var pCen = map(centroid);
    pts.forEach(function (pt, idx) {
      var vx = pt[0] - pCen[0], vy = pt[1] - pCen[1];
      var len = Math.hypot(vx, vy) || 1;
      svg.appendChild(svgEl("circle", { cx: pt[0], cy: pt[1], r: 4, fill: "#1e3a8a" }));
      svg.appendChild(svgEl("text", {
        x: pt[0] + (vx / len) * 18, y: pt[1] + (vy / len) * 18 + 4,
        "text-anchor": "middle", "font-size": 14, "font-weight": 700, fill: "#0f172a"
      }, labels[idx]));
    });

    // Side length annotations
    if (opts.showSides !== false) {
      var pairs = [[pA, pB, round2(ab)], [pB, pC, round2(bc)], [pC, pA, round2(ca)]];
      pairs.forEach(function (pair) {
        var mx = (pair[0][0] + pair[1][0]) / 2;
        var my = (pair[0][1] + pair[1][1]) / 2;
        svg.appendChild(svgEl("text", {
          x: mx, y: my - 6, "text-anchor": "middle", "font-size": 11, fill: "#475569"
        }, pair[2]));
      });
    }

    el.innerHTML = "";
    el.appendChild(svg);
    return {
      sides: { AB: round2(ab), BC: round2(bc), CA: round2(ca) },
      angles: { A: round2(angleA), B: round2(angleB), C: round2(angleC) },
      area: round2(area),
      centroid: [round2(centroid[0]), round2(centroid[1])]
    };
  }

  function circleGeometry(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var radius = opts.radius || 5;
    var centralAngleDeg = opts.centralAngleDeg !== undefined ? opts.centralAngleDeg : 100;
    var inscribedAngleDeg = centralAngleDeg / 2;
    var chordLength = 2 * radius * Math.sin((centralAngleDeg * Math.PI) / 360);
    var width = opts.width || 420;
    var height = opts.height || 340;
    var cx = width / 2, cy = height / 2, rPx = Math.min(width, height) * 0.34;

    var halfRad = (centralAngleDeg * Math.PI) / 360;
    var pA = [cx - rPx * Math.sin(halfRad), cy + rPx * Math.cos(halfRad)];
    var pB = [cx + rPx * Math.sin(halfRad), cy + rPx * Math.cos(halfRad)];
    var pP = [cx, cy - rPx];

    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      style: "max-width:" + width + "px;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;display:block;"
    });
    svg.appendChild(svgEl("circle", { cx: cx, cy: cy, r: rPx, fill: "rgba(14,165,233,0.06)", stroke: "#0284c7", "stroke-width": 2.5 }));
    // Radii OA, OB
    svg.appendChild(svgEl("line", { x1: cx, y1: cy, x2: pA[0], y2: pA[1], stroke: "#dc2626", "stroke-width": 2 }));
    svg.appendChild(svgEl("line", { x1: cx, y1: cy, x2: pB[0], y2: pB[1], stroke: "#dc2626", "stroke-width": 2 }));
    // Chord AB
    svg.appendChild(svgEl("line", { x1: pA[0], y1: pA[1], x2: pB[0], y2: pB[1], stroke: "#1e293b", "stroke-width": 2.5 }));
    // Inscribed lines PA, PB
    if (opts.showInscribed !== false) {
      svg.appendChild(svgEl("line", { x1: pP[0], y1: pP[1], x2: pA[0], y2: pA[1], stroke: "#059669", "stroke-width": 1.8, "stroke-dasharray": "5 4" }));
      svg.appendChild(svgEl("line", { x1: pP[0], y1: pP[1], x2: pB[0], y2: pB[1], stroke: "#059669", "stroke-width": 1.8, "stroke-dasharray": "5 4" }));
      svg.appendChild(svgEl("circle", { cx: pP[0], cy: pP[1], r: 4, fill: "#059669" }));
      svg.appendChild(svgEl("text", { x: pP[0] + 8, y: pP[1] - 8, "font-size": 13, "font-weight": 700, fill: "#059669" }, "P (" + round2(inscribedAngleDeg) + "°)"));
    }
    svg.appendChild(svgEl("circle", { cx: cx, cy: cy, r: 4, fill: "#dc2626" }));
    svg.appendChild(svgEl("text", { x: cx + 8, y: cy + 4, "font-size": 13, "font-weight": 700, fill: "#dc2626" }, "O (" + round2(centralAngleDeg) + "°)"));
    svg.appendChild(svgEl("text", { x: pA[0] - 18, y: pA[1] + 14, "font-size": 13, "font-weight": 700, fill: "#0f172a" }, "A"));
    svg.appendChild(svgEl("text", { x: pB[0] + 8, y: pB[1] + 14, "font-size": 13, "font-weight": 700, fill: "#0f172a" }, "B"));

    el.innerHTML = "";
    el.appendChild(svg);
    return {
      radius: round2(radius),
      chordLength: round2(chordLength),
      centralAngleDeg: round2(centralAngleDeg),
      inscribedAngleDeg: round2(inscribedAngleDeg)
    };
  }

  var _boardSeq = 0;

  function _registerControl(desc) {
    if (global.MathStageReactive && typeof global.MathStageReactive.registerControl === "function") {
      return global.MathStageReactive.registerControl(desc);
    }
    if (!Array.isArray(global.__MATHSTAGE_CONTROLS__)) {
      global.__MATHSTAGE_CONTROLS__ = [];
    }
    global.__MATHSTAGE_CONTROLS__.push(desc);
    return desc;
  }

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
          _registerControl({
            id: pOpts.id || ("point_" + (pOpts.name || (++_boardSeq))),
            kind: "drag_point",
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
        _registerControl({
          id: gOpts.id || ("glider_" + (gOpts.name || (++_boardSeq))),
          kind: "drag_on_path",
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
        _registerControl({
          id: sOpts.id || ("board_slider_" + (sOpts.name || (++_boardSeq))),
          kind: "slider",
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

  global.MathStageGeom = Object.freeze({
    coordPlane: coordPlane,
    triangle: triangle,
    circleGeometry: circleGeometry
  });

  global.MathStageBoard = Object.freeze({
    create: createBoard
  });
})(typeof window !== "undefined" ? window : globalThis);
