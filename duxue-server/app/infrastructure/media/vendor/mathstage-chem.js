/* MathStage Chemistry Primitives (offline, zero-dependency, deterministic K-12 layout) */
(function (global) {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var ELEMENTS = [
    null,
    ["H", "氢"], ["He", "氦"], ["Li", "锂"], ["Be", "铍"], ["B", "硼"],
    ["C", "碳"], ["N", "氮"], ["O", "氧"], ["F", "氟"], ["Ne", "氖"],
    ["Na", "钠"], ["Mg", "镁"], ["Al", "铝"], ["Si", "硅"], ["P", "磷"],
    ["S", "硫"], ["Cl", "氯"], ["Ar", "氩"], ["K", "钾"], ["Ca", "钙"]
  ];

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

  function computeShells(electrons) {
    var caps = [2, 8, 8, 2];
    var left = Math.max(0, Math.min(20, electrons));
    var shells = [];
    for (var i = 0; i < caps.length && left > 0; i++) {
      var take = Math.min(caps[i], left);
      shells.push(take);
      left -= take;
    }
    return shells;
  }

  function atomicShell(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var z = Math.max(1, Math.min(20, parseInt(opts.atomicNumber || 11, 10)));
    var charge = parseInt(opts.charge || 0, 10) || 0;
    var totalElectrons = Math.max(0, z - charge);
    var shells = computeShells(totalElectrons);
    var meta = ELEMENTS[z] || ["X", "未知"];

    var width = opts.width || 360;
    var height = opts.height || 220;
    var cx = 92, cy = height / 2;

    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      style: "max-width:" + width + "px;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;display:block;"
    });

    // Nucleus
    svg.appendChild(svgEl("circle", { cx: cx, cy: cy, r: 28, fill: "#fee2e2", stroke: "#dc2626", "stroke-width": 2.5 }));
    svg.appendChild(svgEl("text", { x: cx, y: cy + 6, "text-anchor": "middle", "font-size": 18, "font-weight": 800, fill: "#991b1b" }, "+" + z));

    // Standard Chinese textbook right-opening electron shell arcs
    shells.forEach(function (count, idx) {
      var r = 56 + idx * 38;
      var a = 0.72; // radians above/below horizontal
      var x1 = cx + r * Math.cos(-a), y1 = cy + r * Math.sin(-a);
      var x2 = cx + r * Math.cos(a), y2 = cy + r * Math.sin(a);
      svg.appendChild(svgEl("path", {
        d: "M " + round2(x1) + " " + round2(y1) + " A " + r + " " + r + " 0 0 1 " + round2(x2) + " " + round2(y2),
        fill: "none", stroke: "#1e3a8a", "stroke-width": 2.2
      }));
      // Mask behind number
      svg.appendChild(svgEl("circle", { cx: cx + r, cy: cy, r: 12, fill: "#ffffff" }));
      svg.appendChild(svgEl("text", {
        x: cx + r, y: cy + 5, "text-anchor": "middle", "font-size": 16, "font-weight": 700, fill: "#1d4ed8"
      }, count));
    });

    var ionSuffix = charge === 0 ? "" : (Math.abs(charge) === 1 ? (charge > 0 ? "⁺" : "⁻") : (Math.abs(charge) + (charge > 0 ? "⁺" : "⁻")));
    svg.appendChild(svgEl("text", {
      x: 16, y: 26, "font-size": 14, "font-weight": 700, fill: "#0f172a"
    }, meta[1] + " (" + meta[0] + ionSuffix + ")"));

    el.innerHTML = "";
    el.appendChild(svg);
    return {
      symbol: meta[0],
      name: meta[1],
      atomicNumber: z,
      charge: charge,
      shells: shells,
      totalElectrons: totalElectrons
    };
  }

  function apparatus(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var generator = String(opts.generator || "solid_heat");
    var collector = String(opts.collector || "water_displacement");
    var heating = opts.heating !== false && generator === "solid_heat";
    var bubbling = opts.bubbling !== false;
    var gasLabel = String(opts.gasLabel || "O₂");

    var width = opts.width || 580;
    var height = opts.height || 300;
    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      style: "max-width:" + width + "px;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;display:block;"
    });

    // Generator on left
    var tubeStartX = 210, tubeStartY = 115;
    if (generator === "solid_heat") {
      // Tilted test tube + alcohol lamp
      svg.appendChild(svgEl("rect", {
        x: 75, y: 98, width: 130, height: 30, rx: 14, fill: "#f8fafc", stroke: "#334155", "stroke-width": 2.2,
        transform: "rotate(10 140 113)"
      }));
      svg.appendChild(svgEl("rect", {
        x: 82, y: 106, width: 42, height: 14, rx: 6, fill: "#64748b",
        transform: "rotate(10 140 113)"
      }));
      // Alcohol lamp
      svg.appendChild(svgEl("rect", { x: 86, y: 205, width: 52, height: 36, rx: 6, fill: "#e0f2fe", stroke: "#0284c7", "stroke-width": 2 }));
      if (heating) {
        svg.appendChild(svgEl("path", { d: "M 112 168 Q 124 186 112 204 Q 100 186 112 168 Z", fill: "#f97316" }));
      }
      svg.appendChild(svgEl("text", { x: 112, y: 262, "text-anchor": "middle", "font-size": 12, fill: "#475569" }, "固固加热发生装置"));
      tubeStartX = 204;
      tubeStartY = 123;
    } else {
      // Conical flask + thistle funnel
      svg.appendChild(svgEl("polygon", {
        points: "120,105 150,105 186,232 84,232",
        fill: "#f8fafc", stroke: "#334155", "stroke-width": 2.2
      }));
      svg.appendChild(svgEl("polygon", {
        points: "96,192 174,192 184,230 86,230",
        fill: "rgba(56,189,248,0.35)"
      }));
      svg.appendChild(svgEl("line", { x1: 126, y1: 52, x2: 126, y2: 215, stroke: "#334155", "stroke-width": 2 }));
      svg.appendChild(svgEl("polygon", { points: "110,40 142,40 130,56 122,56", fill: "#ffffff", stroke: "#334155", "stroke-width": 2 }));
      svg.appendChild(svgEl("text", { x: 135, y: 262, "text-anchor": "middle", "font-size": 12, fill: "#475569" }, "固液常温发生装置"));
      tubeStartX = 144;
      tubeStartY = 105;
    }

    // Delivery tube & Collector on right
    if (collector === "water_displacement") {
      // Water trough
      svg.appendChild(svgEl("rect", { x: 325, y: 175, width: 195, height: 70, fill: "rgba(56,189,248,0.22)", stroke: "#0284c7", "stroke-width": 2 }));
      // Inverted gas jar
      svg.appendChild(svgEl("rect", { x: 385, y: 92, width: 78, height: 112, rx: 4, fill: "rgba(254,249,195,0.55)", stroke: "#334155", "stroke-width": 2.2 }));
      svg.appendChild(svgEl("path", {
        d: "M " + tubeStartX + " " + tubeStartY + " L 285 " + tubeStartY + " L 285 215 L 415 215 L 415 198",
        fill: "none", stroke: "#334155", "stroke-width": 2.5
      }));
      if (bubbling) {
        [184, 166, 148].forEach(function (by, idx) {
          svg.appendChild(svgEl("circle", { cx: 418 + idx * 4, cy: by, r: 4, fill: "#ffffff", stroke: "#0284c7", "stroke-width": 1.4 }));
        });
      }
      svg.appendChild(svgEl("text", { x: 424, y: 126, "text-anchor": "middle", "font-size": 14, "font-weight": 700, fill: "#0f172a" }, gasLabel));
      svg.appendChild(svgEl("text", { x: 424, y: 268, "text-anchor": "middle", "font-size": 12, fill: "#475569" }, "排水集气法"));
    } else if (collector === "downward_air") {
      svg.appendChild(svgEl("rect", { x: 385, y: 85, width: 78, height: 132, rx: 4, fill: "rgba(254,249,195,0.45)", stroke: "#334155", "stroke-width": 2.2 }));
      svg.appendChild(svgEl("path", {
        d: "M " + tubeStartX + " " + tubeStartY + " L 310 " + tubeStartY + " L 310 225 L 424 225 L 424 102",
        fill: "none", stroke: "#334155", "stroke-width": 2.5
      }));
      svg.appendChild(svgEl("text", { x: 424, y: 150, "text-anchor": "middle", "font-size": 14, "font-weight": 700, fill: "#0f172a" }, gasLabel));
      svg.appendChild(svgEl("text", { x: 424, y: 262, "text-anchor": "middle", "font-size": 12, fill: "#475569" }, "向下排空气法"));
    } else {
      svg.appendChild(svgEl("rect", { x: 385, y: 105, width: 78, height: 132, rx: 4, fill: "rgba(254,249,195,0.45)", stroke: "#334155", "stroke-width": 2.2 }));
      svg.appendChild(svgEl("path", {
        d: "M " + tubeStartX + " " + tubeStartY + " L 424 " + tubeStartY + " L 424 222",
        fill: "none", stroke: "#334155", "stroke-width": 2.5
      }));
      svg.appendChild(svgEl("text", { x: 424, y: 170, "text-anchor": "middle", "font-size": 14, "font-weight": 700, fill: "#0f172a" }, gasLabel));
      svg.appendChild(svgEl("text", { x: 424, y: 262, "text-anchor": "middle", "font-size": 12, fill: "#475569" }, "向上排空气法"));
    }

    el.innerHTML = "";
    el.appendChild(svg);
    return { generator: generator, collector: collector, heating: heating, bubbling: bubbling, gasLabel: gasLabel };
  }

  function strongAcidBasePh(acidConc, acidVol, baseConc, baseVol) {
    var totalVol = Math.max(1e-6, acidVol + baseVol);
    var molH = acidConc * acidVol;
    var molOH = baseConc * baseVol;
    var diff = molH - molOH;
    if (Math.abs(diff) < 1e-9) return 7.0;
    if (diff > 0) return -Math.log10(diff / totalVol);
    return 14.0 + Math.log10((-diff) / totalVol);
  }

  function titrationCurve(target, opts) {
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var acidConc = Number(opts.acidConc || 0.1);
    var acidVol = Number(opts.acidVol || 20);
    var baseConc = Number(opts.baseConc || 0.1);
    var maxBaseVol = Number(opts.maxBaseVol || 40);
    var eqVol = (acidConc * acidVol) / baseConc;
    var currentVol = opts.currentBaseVol !== undefined ? Number(opts.currentBaseVol) : eqVol;
    var currentPh = strongAcidBasePh(acidConc, acidVol, baseConc, currentVol);
    var indicator = String(opts.indicator || "phenolphthalein");

    var width = opts.width || 520;
    var height = opts.height || 320;
    var padL = 52, padR = 24, padT = 26, padB = 42;

    function toX(v) { return padL + (v / maxBaseVol) * (width - padL - padR); }
    function toY(ph) { return height - padB - (ph / 14) * (height - padT - padB); }

    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      style: "max-width:" + width + "px;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;display:block;"
    });

    // Indicator color band
    if (indicator === "phenolphthalein") {
      svg.appendChild(svgEl("rect", {
        x: padL, y: toY(10.0), width: width - padL - padR, height: toY(8.2) - toY(10.0),
        fill: "rgba(236,72,153,0.16)"
      }));
      svg.appendChild(svgEl("text", { x: width - padR - 4, y: toY(9.2), "text-anchor": "end", "font-size": 11, fill: "#be185d" }, "酚酞变色区间 (8.2-10.0)"));
    } else if (indicator === "methyl_orange") {
      svg.appendChild(svgEl("rect", {
        x: padL, y: toY(4.4), width: width - padL - padR, height: toY(3.1) - toY(4.4),
        fill: "rgba(245,158,11,0.18)"
      }));
      svg.appendChild(svgEl("text", { x: width - padR - 4, y: toY(3.7), "text-anchor": "end", "font-size": 11, fill: "#b45309" }, "甲基橙变色区间 (3.1-4.4)"));
    }

    // Axes
    svg.appendChild(svgEl("line", { x1: padL, y1: height - padB, x2: width - padR, y2: height - padB, stroke: "#1e293b", "stroke-width": 2 }));
    svg.appendChild(svgEl("line", { x1: padL, y1: height - padB, x2: padL, y2: padT, stroke: "#1e293b", "stroke-width": 2 }));
    [0, 2, 4, 7, 10, 12, 14].forEach(function (ph) {
      svg.appendChild(svgEl("text", { x: padL - 8, y: toY(ph) + 4, "text-anchor": "end", "font-size": 11, fill: "#64748b" }, ph));
    });
    svg.appendChild(svgEl("text", { x: padL - 36, y: padT + 4, "font-size": 12, "font-weight": 700, fill: "#1e293b" }, "pH"));
    svg.appendChild(svgEl("text", { x: width / 2, y: height - 10, "text-anchor": "middle", "font-size": 12, "font-weight": 700, fill: "#1e293b" }, "V(NaOH) / mL"));

    // Curve path
    var pts = [];
    for (var i = 0; i <= 200; i++) {
      var v = (i / 200) * maxBaseVol;
      var phVal = Math.max(0, Math.min(14, strongAcidBasePh(acidConc, acidVol, baseConc, v)));
      pts.push((i === 0 ? "M" : "L") + round2(toX(v)) + " " + round2(toY(phVal)));
    }
    svg.appendChild(svgEl("path", { d: pts.join(" "), fill: "none", stroke: "#2563eb", "stroke-width": 2.5 }));

    // Current point
    var cxPt = toX(Math.max(0, Math.min(maxBaseVol, currentVol)));
    var cyPt = toY(Math.max(0, Math.min(14, currentPh)));
    svg.appendChild(svgEl("circle", { cx: cxPt, cy: cyPt, r: 5, fill: "#dc2626", stroke: "#fff", "stroke-width": 1.5 }));
    svg.appendChild(svgEl("text", {
      x: Math.min(width - 130, cxPt + 8), y: Math.max(padT + 14, cyPt - 8),
      "font-size": 12, "font-weight": 700, fill: "#dc2626"
    }, "V=" + round2(currentVol) + "mL, pH=" + round2(currentPh)));

    el.innerHTML = "";
    el.appendChild(svg);
    return {
      equivalenceVol: round2(eqVol),
      currentBaseVol: round2(currentVol),
      currentPh: round2(currentPh)
    };
  }

  global.MathStageChem = Object.freeze({
    atomicShell: atomicShell,
    apparatus: apparatus,
    titrationCurve: titrationCurve
  });
})(typeof window !== "undefined" ? window : globalThis);
