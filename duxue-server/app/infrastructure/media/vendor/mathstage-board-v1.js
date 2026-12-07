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

  global.MathStageBoard = Object.freeze({
    create: createBoard
  });
})(typeof window !== "undefined" ? window : globalThis);
