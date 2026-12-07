/* MathStage Physics Primitives (offline, zero-dependency, deterministic K-12 layout) */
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

  function forceDiagram(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var width = opts.width || 480;
    var height = opts.height || 340;
    var cx = width / 2;
    var cy = height / 2;
    var surface = String(opts.surface || "horizontal");
    var inclineDeg = opts.inclineDeg || 30;
    var forces = opts.forces || [
      { label: "G", angleDeg: -90, magnitude: 10, color: "#dc2626" },
      { label: "N", angleDeg: 90, magnitude: 10, color: "#2563eb" }
    ];

    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      style: "max-width:" + width + "px;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;display:block;"
    });

    // Surface / incline / ceiling
    if (surface === "horizontal") {
      svg.appendChild(svgEl("line", { x1: 60, y1: cy + 28, x2: width - 60, y2: cy + 28, stroke: "#475569", "stroke-width": 3 }));
    } else if (surface === "incline") {
      var rad = (inclineDeg * Math.PI) / 180;
      var dx = 160 * Math.cos(rad), dy = 160 * Math.sin(rad);
      svg.appendChild(svgEl("line", {
        x1: cx - dx, y1: cy + dy + 22, x2: cx + dx, y2: cy - dy + 22,
        stroke: "#475569", "stroke-width": 3
      }));
    } else if (surface === "hanging") {
      svg.appendChild(svgEl("line", { x1: cx - 70, y1: 30, x2: cx + 70, y2: 30, stroke: "#475569", "stroke-width": 4 }));
      svg.appendChild(svgEl("line", { x1: cx, y1: 30, x2: cx, y2: cy - 22, stroke: "#64748b", "stroke-width": 2 }));
    }

    // Object block
    var rot = surface === "incline" ? -inclineDeg : 0;
    svg.appendChild(svgEl("rect", {
      x: cx - 28, y: cy - 22, width: 56, height: 44, rx: 6,
      fill: "#e0f2fe", stroke: "#0284c7", "stroke-width": 2,
      transform: rot ? "rotate(" + rot + " " + cx + " " + cy + ")" : undefined
    }));
    svg.appendChild(svgEl("circle", { cx: cx, cy: cy, r: 3.5, fill: "#0f172a" }));

    var maxMag = Math.max.apply(null, forces.map(function (f) { return Math.abs(f.magnitude || 1); }).concat([1]));
    var netFx = 0, netFy = 0;

    forces.forEach(function (f) {
      var mag = Number(f.magnitude || 0);
      var rad = ((f.angleDeg || 0) * Math.PI) / 180;
      netFx += mag * Math.cos(rad);
      netFy += mag * Math.sin(rad);
      var len = 36 + (Math.abs(mag) / maxMag) * 78;
      var ex = cx + len * Math.cos(rad);
      var ey = cy - len * Math.sin(rad);
      var color = f.color || "#dc2626";

      svg.appendChild(svgEl("line", { x1: cx, y1: cy, x2: ex, y2: ey, stroke: color, "stroke-width": 2.8 }));
      // Arrowhead
      var head = 9;
      var a1 = rad + Math.PI * 0.85, a2 = rad - Math.PI * 0.85;
      svg.appendChild(svgEl("polygon", {
        points: round2(ex) + "," + round2(ey) + " " +
          round2(ex + head * Math.cos(a1)) + "," + round2(ey - head * Math.sin(a1)) + " " +
          round2(ex + head * Math.cos(a2)) + "," + round2(ey - head * Math.sin(a2)),
        fill: color
      }));

      if (opts.showComponents && Math.abs(Math.cos(rad)) > 0.05 && Math.abs(Math.sin(rad)) > 0.05) {
        svg.appendChild(svgEl("line", { x1: ex, y1: ey, x2: ex, y2: cy, stroke: color, "stroke-width": 1.2, "stroke-dasharray": "4 3" }));
        svg.appendChild(svgEl("line", { x1: ex, y1: ey, x2: cx, y2: ey, stroke: color, "stroke-width": 1.2, "stroke-dasharray": "4 3" }));
      }

      svg.appendChild(svgEl("text", {
        x: ex + 10 * Math.cos(rad), y: ey - 10 * Math.sin(rad) + 4,
        "font-size": 13, "font-weight": 700, fill: color
      }, (f.label || "F") + " (" + round2(mag) + "N)"));
    });

    var netMag = Math.hypot(netFx, netFy);
    var netAngle = Math.atan2(netFy, netFx) * 180 / Math.PI;
    el.innerHTML = "";
    el.appendChild(svg);
    return {
      netFx: round2(netFx),
      netFy: round2(netFy),
      netMagnitude: round2(netMag),
      netAngleDeg: round2(netAngle)
    };
  }

  function circuit(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var mode = String(opts.mode || "series").toLowerCase();
    var voltage = Number(opts.voltage !== undefined ? opts.voltage : 6);
    var switchClosed = opts.switchClosed !== false;
    var resistors = (opts.resistors && opts.resistors.length)
      ? opts.resistors
      : [{ label: "R1", ohms: 10 }, { label: "R2", ohms: 20 }];

    var totalR = 0;
    var branches = [];
    if (mode === "parallel") {
      var invSum = 0;
      resistors.forEach(function (r) {
        var ohms = Math.max(0.1, Number(r.ohms || 10));
        invSum += 1 / ohms;
      });
      totalR = 1 / invSum;
      resistors.forEach(function (r) {
        var ohms = Math.max(0.1, Number(r.ohms || 10));
        var cur = switchClosed ? voltage / ohms : 0;
        branches.push({ label: r.label || "R", ohms: round2(ohms), current: round2(cur), voltage: round2(switchClosed ? voltage : 0) });
      });
    } else {
      resistors.forEach(function (r) {
        totalR += Math.max(0.1, Number(r.ohms || 10));
      });
      var iSeries = switchClosed ? voltage / totalR : 0;
      resistors.forEach(function (r) {
        var ohms = Math.max(0.1, Number(r.ohms || 10));
        branches.push({ label: r.label || "R", ohms: round2(ohms), current: round2(iSeries), voltage: round2(iSeries * ohms) });
      });
    }
    var totalCurrent = switchClosed ? voltage / totalR : 0;

    var width = opts.width || 520;
    var height = opts.height || 300;
    var wireColor = switchClosed ? "#0284c7" : "#94a3b8";
    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      style: "max-width:" + width + "px;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;display:block;"
    });

    // Main outer loop frame
    svg.appendChild(svgEl("rect", {
      x: 70, y: 50, width: 380, height: 190, fill: "none", stroke: wireColor, "stroke-width": 2.5
    }));
    // Battery on left
    svg.appendChild(svgEl("rect", { x: 56, y: 120, width: 28, height: 48, fill: "#ffffff" }));
    svg.appendChild(svgEl("line", { x1: 56, y1: 134, x2: 84, y2: 134, stroke: "#dc2626", "stroke-width": 3.5 }));
    svg.appendChild(svgEl("line", { x1: 63, y1: 150, x2: 77, y2: 150, stroke: "#1e293b", "stroke-width": 5 }));
    svg.appendChild(svgEl("text", { x: 20, y: 148, "font-size": 12, "font-weight": 700, fill: "#dc2626" }, round2(voltage) + "V"));

    // Switch on bottom
    svg.appendChild(svgEl("rect", { x: 220, y: 230, width: 64, height: 20, fill: "#ffffff" }));
    svg.appendChild(svgEl("circle", { cx: 226, cy: 240, r: 3.5, fill: "#1e293b" }));
    svg.appendChild(svgEl("circle", { cx: 278, cy: 240, r: 3.5, fill: "#1e293b" }));
    svg.appendChild(svgEl("line", {
      x1: 226, y1: 240, x2: 276, y2: switchClosed ? 240 : 218,
      stroke: "#1e293b", "stroke-width": 2.5
    }));
    svg.appendChild(svgEl("text", { x: 242, y: 268, "font-size": 12, fill: "#475569" }, switchClosed ? "S(闭合)" : "S(断开)"));

    // Ammeter on right
    svg.appendChild(svgEl("circle", { cx: 450, cy: 145, r: 18, fill: "#ffffff", stroke: "#0f766e", "stroke-width": 2.5 }));
    svg.appendChild(svgEl("text", { x: 450, y: 150, "text-anchor": "middle", "font-size": 14, "font-weight": 700, fill: "#0f766e" }, "A"));
    svg.appendChild(svgEl("text", { x: 450, y: 178, "text-anchor": "middle", "font-size": 11, fill: "#0f766e" }, round2(totalCurrent) + "A"));

    // Resistors
    if (mode === "series") {
      var stepX = 320 / branches.length;
      branches.forEach(function (b, idx) {
        var rx = 110 + idx * stepX;
        svg.appendChild(svgEl("rect", { x: rx, y: 38, width: 68, height: 24, rx: 3, fill: "#fef3c7", stroke: "#b45309", "stroke-width": 2 }));
        svg.appendChild(svgEl("text", { x: rx + 34, y: 54, "text-anchor": "middle", "font-size": 11, "font-weight": 700, fill: "#78350f" }, b.label + " " + b.ohms + "Ω"));
        svg.appendChild(svgEl("text", { x: rx + 34, y: 28, "text-anchor": "middle", "font-size": 11, fill: "#1e40af" }, b.voltage + "V"));
      });
    } else {
      branches.forEach(function (b, idx) {
        var by = 50 + idx * 62;
        if (idx > 0) {
          svg.appendChild(svgEl("line", { x1: 140, y1: 50, x2: 140, y2: by, stroke: wireColor, "stroke-width": 2 }));
          svg.appendChild(svgEl("line", { x1: 370, y1: 50, x2: 370, y2: by, stroke: wireColor, "stroke-width": 2 }));
          svg.appendChild(svgEl("line", { x1: 140, y1: by, x2: 370, y2: by, stroke: wireColor, "stroke-width": 2 }));
        }
        svg.appendChild(svgEl("rect", { x: 215, y: by - 12, width: 80, height: 24, rx: 3, fill: "#fef3c7", stroke: "#b45309", "stroke-width": 2 }));
        svg.appendChild(svgEl("text", { x: 255, y: by + 4, "text-anchor": "middle", "font-size": 11, "font-weight": 700, fill: "#78350f" }, b.label + " " + b.ohms + "Ω"));
        svg.appendChild(svgEl("text", { x: 325, y: by - 4, "font-size": 11, fill: "#0f766e" }, b.current + "A"));
      });
    }

    el.innerHTML = "";
    el.appendChild(svg);
    return {
      mode: mode,
      switchClosed: switchClosed,
      voltage: round2(voltage),
      totalResistance: round2(totalR),
      totalCurrent: round2(totalCurrent),
      branches: branches
    };
  }

  function optics(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var lensType = String(opts.lensType || "convex").toLowerCase();
    var fAbs = Math.max(2, Number(opts.focalLength || 10));
    var f = lensType === "concave" ? -fAbs : fAbs;
    var u = Math.max(1, Number(opts.objectDistance || 25));
    var h = Number(opts.objectHeight || 4);

    var denom = (1 / f) - (1 / u);
    var v = Math.abs(denom) < 1e-6 ? Infinity : 1 / denom;
    var m = isFinite(v) ? -v / u : Infinity;
    var nature = "不成像（平行光）";
    if (isFinite(v)) {
      var realVirtual = v > 0 ? "实像" : "虚像";
      var orientation = m < 0 ? "倒立" : "正立";
      var sizeDesc = Math.abs(Math.abs(m) - 1) < 0.05 ? "等大" : (Math.abs(m) > 1 ? "放大" : "缩小");
      nature = orientation + sizeDesc + realVirtual;
    }

    var width = opts.width || 580;
    var height = opts.height || 300;
    var cx = width / 2, cy = height / 2;
    var uMin = opts.uRange ? opts.uRange[0] : 3;
    var uMax = opts.uRange ? opts.uRange[1] : Math.max(40, fAbs * 3.5);
    var visibleExtent = opts.draggableObject ? uMax : Math.max(u, fAbs * 2.2, isFinite(v) ? Math.min(Math.abs(v), 45) : 30);
    var pxPerUnit = Math.min(8, width * 0.42 / visibleExtent);
    var scaleH = pxPerUnit * 1.4;

    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      style: "max-width:" + width + "px;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;display:block;"
    });

    // Principal axis
    svg.appendChild(svgEl("line", { x1: 20, y1: cy, x2: width - 20, y2: cy, stroke: "#64748b", "stroke-width": 1.5, "stroke-dasharray": "6 4" }));
    // Lens
    svg.appendChild(svgEl("line", { x1: cx, y1: 30, x2: cx, y2: height - 30, stroke: "#0284c7", "stroke-width": 3.5 }));
    svg.appendChild(svgEl("text", { x: cx + 6, y: 24, "font-size": 12, "font-weight": 700, fill: "#0284c7" }, lensType === "concave" ? "凹透镜" : "凸透镜"));

    // Focus marks F and 2F
    [-2, -1, 1, 2].forEach(function (k) {
      var fx = cx + k * fAbs * pxPerUnit;
      if (fx > 24 && fx < width - 24) {
        svg.appendChild(svgEl("circle", { cx: fx, cy: cy, r: 3, fill: "#0f172a" }));
        svg.appendChild(svgEl("text", { x: fx, y: cy + 16, "text-anchor": "middle", "font-size": 11, fill: "#475569" }, (Math.abs(k) === 2 ? "2F" : "F")));
      }
    });

    // Object arrow (optional direct drag along principal axis)
    var ox = cx - u * pxPerUnit;
    var oy = cy - h * scaleH;
    var objGroup = svgEl("g", { class: "ms-optics-object" });
    if (opts.draggableObject) {
      objGroup.appendChild(svgEl("rect", {
        x: ox - 18, y: Math.min(cy, oy) - 10, width: 36, height: Math.abs(cy - oy) + 20,
        fill: "transparent"
      }));
      objGroup.appendChild(svgEl("circle", {
        cx: ox, cy: cy, r: 6, fill: "#1d4ed8", stroke: "#ffffff", "stroke-width": 2
      }));
    }
    objGroup.appendChild(svgEl("line", { x1: ox, y1: cy, x2: ox, y2: oy, stroke: "#1d4ed8", "stroke-width": 3 }));
    objGroup.appendChild(svgEl("text", { x: ox, y: oy - 8, "text-anchor": "middle", "font-size": 12, "font-weight": 700, fill: "#1d4ed8" }, opts.draggableObject ? "物(可拖)" : "物"));
    svg.appendChild(objGroup);

    // Rays and Image
    if (isFinite(v)) {
      var ix = cx + v * pxPerUnit;
      var iy = cy - (h * m) * scaleH;
      var clampedIx = Math.max(24, Math.min(width - 24, ix));
      var clampedIy = Math.max(24, Math.min(height - 24, iy));
      // Ray 1: parallel to axis -> through focus
      svg.appendChild(svgEl("line", { x1: ox, y1: oy, x2: cx, y2: oy, stroke: "#f59e0b", "stroke-width": 1.8 }));
      svg.appendChild(svgEl("line", { x1: cx, y1: oy, x2: clampedIx, y2: clampedIy, stroke: "#f59e0b", "stroke-width": 1.8, "stroke-dasharray": v < 0 ? "5 4" : undefined }));
      // Ray 2: through optical center
      svg.appendChild(svgEl("line", { x1: ox, y1: oy, x2: clampedIx, y2: clampedIy, stroke: "#10b981", "stroke-width": 1.6 }));
      // Image arrow
      svg.appendChild(svgEl("line", {
        x1: clampedIx, y1: cy, x2: clampedIx, y2: clampedIy,
        stroke: "#dc2626", "stroke-width": 3, "stroke-dasharray": v < 0 ? "5 3" : undefined
      }));
      svg.appendChild(svgEl("text", {
        x: clampedIx, y: clampedIy + (clampedIy > cy ? 16 : -8),
        "text-anchor": "middle", "font-size": 12, "font-weight": 700, fill: "#dc2626"
      }, "像 (" + nature + ")"));
    }

    var previous = opts.draggableObject && el.querySelector("svg .ms-optics-object");
    if (previous && previous.__dragOptions) {
      // Keep the captured pointer on its original connected group.
      var liveSvg = previous.ownerSVGElement;
      previous.replaceChildren.apply(previous, Array.from(objGroup.childNodes));
      Array.from(liveSvg.children).forEach(function (child) {
        if (child !== previous) child.remove();
      });
      var afterObject = false;
      Array.from(svg.children).forEach(function (child) {
        if (child === objGroup) afterObject = true;
        else liveSvg.insertBefore(child, afterObject ? null : previous);
      });
      objGroup = previous;
    } else {
      el.replaceChildren(svg);
    }

    var result = {
      lensType: lensType,
      focalLength: round2(f),
      objectDistance: round2(u),
      imageDistance: isFinite(v) ? round2(v) : null,
      magnification: isFinite(m) ? round2(m) : null,
      nature: nature
    };

    if (opts.draggableObject && global.MathStageReactive && typeof global.MathStageReactive.bindDrag === "function") {
      if (f > 0 && uMin <= 2 * f && uMax >= 2 * f && Math.abs(2 * f - round2(2 * f)) < 1e-8) {
        objGroup.dataset.doubleFocus = String(round2(2 * f));
      } else {
        delete objGroup.dataset.doubleFocus;
      }
      var onMove = typeof opts.onObjectMove === "function" ? opts.onObjectMove : null;
      global.MathStageReactive.bindDrag(objGroup, {
        id: opts.dragId || "optics_object_u",
        kind: "drag_handle",
        label: "拖动物体改变物距 u",
        axis: "x",
        bounds: { x: [uMin, uMax] },
        snapPoints: [fAbs, fAbs * 2],
        snapThreshold: 0.6,
        toWorld: function (localX) {
          return { x: round2((cx - localX) / pxPerUnit), y: 0 };
        },
        onDrag: function (world) {
          if (onMove) onMove(round2(world.x));
        },
        readValue: function () { return round2(u); },
        applyTestStep: function () {
          if (!onMove) return;
          var nextU = Math.abs(u - fAbs * 2) > 1 ? fAbs * 2 : fAbs * 1.5;
          onMove(round2(nextU));
        },
        readDerivedMetrics: function () {
          return {
            objectDistance: result.objectDistance,
            imageDistance: result.imageDistance === null ? "Infinity" : result.imageDistance,
            nature: result.nature
          };
        }
      });
    }

    return result;
  }

  global.MathStagePhysics = Object.freeze({
    forceDiagram: forceDiagram,
    circuit: circuit,
    optics: optics
  });
})(typeof window !== "undefined" ? window : globalThis);
