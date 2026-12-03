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

  global.MathStageGeom = Object.freeze({
    coordPlane: coordPlane,
    triangle: triangle,
    circleGeometry: circleGeometry
  });
})(typeof window !== "undefined" ? window : globalThis);
