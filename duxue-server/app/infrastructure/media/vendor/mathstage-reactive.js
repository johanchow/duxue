/* MathStage Reactive Engine & Standard Interactive Controls (offline, zero-dependency, MIT) */
(function (global) {
  "use strict";

  var guardianView = typeof document !== "undefined" && document.currentScript &&
    document.currentScript.dataset.guardianView === "true";

  var VALID_KINDS = {
    slider: true,
    toggle: true,
    stepper: true,
    playback: true,
    drag_point: true,
    drag_on_path: true,
    drag_handle: true,
    hotspot_select: true,
    predict_verify: true,
    preset_state: true,
    reset_all: true
  };

  if (!Array.isArray(global.__MATHSTAGE_CONTROLS__)) {
    global.__MATHSTAGE_CONTROLS__ = [];
  }
  var _stores = [];
  var _resetHooks = [];
  var _controlSeq = 0;

  function resolveEl(target) {
    if (!target) return null;
    if (typeof target === "string") return document.querySelector(target);
    return target;
  }

  function cloneValue(v) {
    if (v === null || typeof v !== "object") return v;
    if (Array.isArray(v)) return v.map(cloneValue);
    var out = {};
    Object.keys(v).forEach(function (k) { out[k] = cloneValue(v[k]); });
    return out;
  }

  function clamp(val, min, max) {
    if (min !== undefined && val < min) return min;
    if (max !== undefined && val > max) return max;
    return val;
  }

  function applySnap(val, snapPoints, threshold) {
    if (!Array.isArray(snapPoints) || snapPoints.length === 0) return val;
    var tol = threshold !== undefined ? threshold : 0.35;
    for (var i = 0; i < snapPoints.length; i++) {
      var sp = typeof snapPoints[i] === "object" ? snapPoints[i].value : snapPoints[i];
      if (Math.abs(val - sp) <= tol) return sp;
    }
    return val;
  }

  function roundStep(val, step) {
    if (!step || step <= 0) return val;
    var inv = Math.round(1 / step);
    if (Math.abs(inv * step - 1) < 1e-6) {
      return Math.round(val * inv) / inv;
    }
    return Math.round(val / step) * step;
  }

  function ensureStyles() {
    if (typeof document === "undefined" || !document.head) return;
    if (document.getElementById("ms-reactive-styles")) return;
    var style = document.createElement("style");
    style.id = "ms-reactive-styles";
    style.textContent = [
      ".ms-ctrl{font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Segoe UI',sans-serif;color:#0f172a;font-size:14px;box-sizing:border-box;}",
      ".ms-slider-wrap{display:flex;flex-direction:column;gap:6px;padding:8px 10px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;}",
      ".ms-slider-head{display:flex;justify-content:space-between;align-items:center;gap:8px;font-weight:600;}",
      ".ms-slider-val{font-variant-numeric:tabular-nums;color:#2563eb;background:#eff6ff;padding:2px 8px;border-radius:999px;font-size:13px;}",
      ".ms-slider-input{width:100%;accent-color:#2563eb;cursor:pointer;height:22px;margin:0;}",
      ".ms-snap-row{display:flex;flex-wrap:wrap;gap:4px;margin-top:2px;}",
      ".ms-snap-chip{border:1px solid #cbd5e1;background:#fff;color:#475569;border-radius:999px;padding:2px 8px;font-size:11px;cursor:pointer;}",
      ".ms-snap-chip:hover{border-color:#2563eb;color:#2563eb;}",
      ".ms-toggle-label{display:inline-flex;align-items:center;gap:8px;padding:7px 12px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;cursor:pointer;user-select:none;font-weight:500;}",
      ".ms-toggle-label input{width:16px;height:16px;accent-color:#2563eb;cursor:pointer;}",
      ".ms-btn-group{display:inline-flex;flex-wrap:wrap;align-items:center;gap:8px;}",
      ".ms-btn{border:1px solid #cbd5e1;background:#fff;color:#0f172a;border-radius:8px;padding:6px 12px;font-size:13px;font-weight:600;cursor:pointer;transition:all .15s;}",
      ".ms-btn:hover{border-color:#2563eb;color:#2563eb;background:#eff6ff;}",
      ".ms-btn:disabled{opacity:.45;cursor:not-allowed;}",
      ".ms-btn-primary{background:#2563eb;border-color:#2563eb;color:#fff;}",
      ".ms-btn-primary:hover{background:#1d4ed8;color:#fff;}",
      ".ms-btn-active{background:#eff6ff;border-color:#2563eb;color:#1d4ed8;}",
      ".ms-step-badge{font-size:13px;font-weight:600;color:#334155;padding:0 4px;font-variant-numeric:tabular-nums;}",
      ".ms-predict-box{display:flex;flex-direction:column;gap:8px;padding:10px 12px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;}",
      ".ms-predict-result{font-size:13px;line-height:1.5;padding:6px 10px;border-radius:8px;display:none;}",
      ".ms-predict-ok{background:#ecfdf5;color:#065f46;border:1px solid #a7f3d0;}",
      ".ms-predict-diff{background:#fff7ed;color:#9a3412;border:1px solid #fed7aa;}"
    ].join("");
    document.head.appendChild(style);
  }

  function registerControl(desc) {
    if (!desc || !desc.kind || !VALID_KINDS[desc.kind]) {
      throw new Error("Invalid MathStage control kind: " + (desc && desc.kind));
    }
    var id = String(desc.id || (desc.kind + "_" + (++_controlSeq)));
    if (desc.element) desc.element.setAttribute("data-ms-control", id);
    var entry = {
      id: id,
      kind: desc.kind,
      outputSelector: desc.outputSelector || null,
      label: String(desc.label || id),
      readValue: typeof desc.readValue === "function" ? desc.readValue : function () { return null; },
      applyTestStep: typeof desc.applyTestStep === "function" ? desc.applyTestStep : function () {},
      readDerivedMetrics: typeof desc.readDerivedMetrics === "function" ? desc.readDerivedMetrics : undefined
    };
    var list = global.__MATHSTAGE_CONTROLS__;
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === id) {
        list[i] = entry;
        return entry;
      }
    }
    list.push(entry);
    return entry;
  }

  function clearControls() {
    global.__MATHSTAGE_CONTROLS__.length = 0;
  }

  function onResetAll(fn) {
    if (typeof fn === "function") _resetHooks.push(fn);
  }

  function resetAll() {
    _stores.forEach(function (s) { s.reset(); });
    _resetHooks.forEach(function (fn) {
      fn();
    });
  }

  function createStore(initialState) {
    var _initial = cloneValue(initialState || {});
    var _state = cloneValue(_initial);
    var _derived = {};
    var _listeners = [];

    function computeAll() {
      var snap = cloneValue(_state);
      Object.keys(_derived).forEach(function (name) {
        snap[name] = _derived[name](snap);
      });
      return snap;
    }

    function notify(changedKeys) {
      var snap = computeAll();
      _listeners.forEach(function (fn) {
        fn(snap, changedKeys);
      });
    }

    var store = {
      get: function (key) {
        if (arguments.length === 0 || key === undefined) {
          return computeAll();
        }
        if (Object.prototype.hasOwnProperty.call(_derived, key)) {
          return _derived[key](computeAll());
        }
        return _state[key];
      },
      set: function (key, value) {
        if (_state[key] === value) return store;
        _state[key] = value;
        notify([key]);
        return store;
      },
      patch: function (partial) {
        if (!partial || typeof partial !== "object") return store;
        var changed = [];
        Object.keys(partial).forEach(function (k) {
          if (_state[k] !== partial[k]) {
            _state[k] = partial[k];
            changed.push(k);
          }
        });
        if (changed.length > 0) notify(changed);
        return store;
      },
      derived: function (name, fn) {
        _derived[name] = fn;
        return store;
      },
      snapshot: function () {
        return computeAll();
      },
      setState: function (snap) {
        if (!snap || typeof snap !== "object") return store;
        var changed = [];
        Object.keys(_initial).forEach(function (k) {
          if (Object.prototype.hasOwnProperty.call(snap, k) && _state[k] !== snap[k]) {
            _state[k] = cloneValue(snap[k]);
            changed.push(k);
          }
        });
        if (changed.length > 0) notify(changed);
        return store;
      },
      reset: function () {
        _state = cloneValue(_initial);
        notify(Object.keys(_initial));
        return store;
      },
      subscribe: function (fn, emitImmediately) {
        if (typeof fn !== "function") return function () {};
        _listeners.push(fn);
        if (emitImmediately !== false) {
          fn(computeAll(), Object.keys(_state));
        }
        return function () {
          var idx = _listeners.indexOf(fn);
          if (idx >= 0) _listeners.splice(idx, 1);
        };
      }
    };

    _stores.push(store);
    return store;
  }

  function slider(target, store, key, opts) {
    ensureStyles();
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var min = opts.min !== undefined ? Number(opts.min) : 0;
    var max = opts.max !== undefined ? Number(opts.max) : 100;
    var step = opts.step !== undefined ? Number(opts.step) : 1;
    var label = opts.label || key;
    var unit = opts.unit || "";
    var snapPoints = opts.snapPoints || [];
    var snapThreshold = opts.snapThreshold !== undefined ? opts.snapThreshold : (max - min) * 0.025;
    var fmt = typeof opts.format === "function"
      ? opts.format
      : function (v) { return String(roundStep(Number(v), step)) + unit; };

    var wrap = document.createElement("div");
    wrap.className = "ms-ctrl ms-slider-wrap";
    var head = document.createElement("div");
    head.className = "ms-slider-head";
    var lbl = document.createElement("span");
    lbl.textContent = label;
    var badge = document.createElement("span");
    badge.className = "ms-slider-val";
    head.appendChild(lbl);
    head.appendChild(badge);

    var input = document.createElement("input");
    input.type = "range";
    input.className = "ms-slider-input";
    input.min = String(min);
    input.max = String(max);
    input.step = String(step);
    input.setAttribute("aria-label", label);

    wrap.appendChild(head);
    wrap.appendChild(input);

    if (snapPoints.length > 0) {
      var snapRow = document.createElement("div");
      snapRow.className = "ms-snap-row";
      snapPoints.forEach(function (sp) {
        var val = typeof sp === "object" ? sp.value : sp;
        var text = typeof sp === "object" ? (sp.label || fmt(val)) : fmt(val);
        var chip = document.createElement("button");
        chip.type = "button";
        chip.className = "ms-snap-chip";
        chip.textContent = text;
        chip.addEventListener("click", function () {
          store.set(key, val);
        });
        snapRow.appendChild(chip);
      });
      wrap.appendChild(snapRow);
    }

    input.addEventListener("input", function () {
      var raw = Number(input.value);
      var snapped = applySnap(raw, snapPoints, snapThreshold);
      var finalVal = clamp(roundStep(snapped, step), min, max);
      store.set(key, finalVal);
    });

    store.subscribe(function (snap) {
      var cur = Number(snap[key]);
      if (!isNaN(cur)) {
        input.value = String(cur);
        badge.textContent = fmt(cur);
      }
    });

    el.innerHTML = "";
    el.appendChild(wrap);

    registerControl({
      id: opts.id || ("slider_" + key),
      kind: "slider", element: input,
      outputSelector: opts.outputSelector,
      label: label,
      readValue: function () { return store.get(key); },
      applyTestStep: function () {
        var cur = Number(store.get(key));
        var mid = roundStep(min + (max - min) * 0.65, step);
        if (Math.abs(mid - cur) < step * 0.5) {
          mid = roundStep(min + (max - min) * 0.3, step);
        }
        if (Math.abs(mid - cur) < step * 0.5) {
          mid = cur + step <= max ? roundStep(cur + step, step) : roundStep(cur - step, step);
        }
        store.set(key, clamp(mid, min, max));
      },
      readDerivedMetrics: opts.readDerivedMetrics
    });
    return wrap;
  }

  function toggle(target, store, key, opts) {
    ensureStyles();
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var label = opts.label || key;

    var lbl = document.createElement("label");
    lbl.className = "ms-ctrl ms-toggle-label";
    var input = document.createElement("input");
    input.type = "checkbox";
    var span = document.createElement("span");
    span.textContent = label;
    lbl.appendChild(input);
    lbl.appendChild(span);

    input.addEventListener("change", function () {
      store.set(key, Boolean(input.checked));
    });
    store.subscribe(function (snap) {
      input.checked = Boolean(snap[key]);
    });

    el.innerHTML = "";
    el.appendChild(lbl);

    registerControl({
      id: opts.id || ("toggle_" + key),
      kind: "toggle", element: input,
      label: label,
      readValue: function () { return Boolean(store.get(key)); },
      applyTestStep: function () { store.set(key, !store.get(key)); }
    });
    return lbl;
  }

  function stepper(target, store, key, opts) {
    ensureStyles();
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var min = opts.min !== undefined ? opts.min : 0;
    var max = opts.max !== undefined ? opts.max : 5;
    var step = opts.step || 1;
    var label = opts.label || "步骤控制";
    var labels = Array.isArray(opts.labels) ? opts.labels : null;

    var box = document.createElement("div");
    box.className = "ms-ctrl ms-btn-group";
    var prevBtn = document.createElement("button");
    prevBtn.type = "button";
    prevBtn.className = "ms-btn";
    prevBtn.textContent = "上一步";
    var badge = document.createElement("span");
    badge.className = "ms-step-badge";
    var nextBtn = document.createElement("button");
    nextBtn.type = "button";
    nextBtn.className = "ms-btn ms-btn-primary";
    nextBtn.textContent = "下一步";

    box.appendChild(prevBtn);
    box.appendChild(badge);
    box.appendChild(nextBtn);

    prevBtn.addEventListener("click", function () {
      var cur = Number(store.get(key) || min);
      store.set(key, clamp(cur - step, min, max));
    });
    nextBtn.addEventListener("click", function () {
      var cur = Number(store.get(key) || min);
      store.set(key, clamp(cur + step, min, max));
    });

    store.subscribe(function (snap) {
      var cur = Number(snap[key] || min);
      prevBtn.disabled = cur <= min;
      nextBtn.disabled = cur >= max;
      if (labels && labels[cur - min]) {
        badge.textContent = labels[cur - min];
      } else {
        badge.textContent = "第 " + cur + " / " + max + " 步";
      }
    });

    el.innerHTML = "";
    el.appendChild(box);

    registerControl({
      id: opts.id || ("stepper_" + key),
      kind: "stepper", element: box,
      label: label,
      readValue: function () { return store.get(key); },
      applyTestStep: function () {
        var cur = Number(store.get(key) || min);
        store.set(key, cur < max ? cur + step : min);
      }
    });
    return box;
  }

  function playback(target, store, key, opts) {
    ensureStyles();
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var min = opts.min !== undefined ? Number(opts.min) : 0;
    var max = opts.max !== undefined ? Number(opts.max) : 10;
    var step = opts.step !== undefined ? Number(opts.step) : 0.2;
    var intervalMs = opts.intervalMs || 80;
    var loop = opts.loop !== false;
    var label = opts.label || "动画播放";
    var timer = null;

    var box = document.createElement("div");
    box.className = "ms-ctrl ms-btn-group";
    var playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "ms-btn ms-btn-primary";
    playBtn.textContent = "播放";
    var stepBtn = document.createElement("button");
    stepBtn.type = "button";
    stepBtn.className = "ms-btn";
    stepBtn.textContent = "单步";

    function advance() {
      var cur = Number(store.get(key) || min);
      var next = roundStep(cur + step, step);
      if (next > max) {
        if (loop) {
          next = min;
        } else {
          stop();
          return;
        }
      }
      store.set(key, next);
    }

    function stop() {
      if (timer) {
        clearInterval(timer);
        timer = null;
      }
      playBtn.textContent = "播放";
    }

    playBtn.addEventListener("click", function () {
      if (timer) {
        stop();
      } else {
        playBtn.textContent = "暂停";
        timer = setInterval(advance, intervalMs);
      }
    });
    stepBtn.addEventListener("click", function () {
      stop();
      advance();
    });
    onResetAll(stop);

    box.appendChild(playBtn);
    box.appendChild(stepBtn);
    el.innerHTML = "";
    el.appendChild(box);

    registerControl({
      id: opts.id || ("playback_" + key),
      kind: "playback", element: stepBtn,
      label: label,
      readValue: function () { return store.get(key); },
      applyTestStep: function () {
        stop();
        advance();
      }
    });
    return { element: box, stop: stop };
  }

  function presetButtons(target, store, presets, opts) {
    ensureStyles();
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var list = Array.isArray(presets) ? presets : [];
    var label = opts.label || "典型场景预设";
    var box = document.createElement("div");
    box.className = "ms-ctrl ms-btn-group";
    var activeIdx = -1;

    onResetAll(function () { activeIdx = -1; });
    list.forEach(function (preset, idx) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ms-btn";
      btn.textContent = preset.label || ("场景 " + (idx + 1));
      btn.addEventListener("click", function () {
        activeIdx = idx;
        store.patch(preset.values || {});
      });
      box.appendChild(btn);
    });

    el.innerHTML = "";
    el.appendChild(box);

    if (list.length > 0) {
      registerControl({
        id: opts.id || "preset_state",
        kind: "preset_state", element: box,
        label: label,
        readValue: function () { return activeIdx; },
        applyTestStep: function () {
          var nextIdx = (activeIdx + 1) % list.length;
          activeIdx = nextIdx;
          store.patch(list[nextIdx].values || {});
        }
      });
    }
    return box;
  }

  function resetButton(target, store, opts) {
    ensureStyles();
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var label = opts.label || "一键重置";
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ms-ctrl ms-btn";
    btn.textContent = label;
    btn.addEventListener("click", function () {
      resetAll();
      if (typeof opts.onReset === "function") opts.onReset();
    });
    el.innerHTML = "";
    el.appendChild(btn);

    registerControl({
      id: opts.id || "reset_all",
      kind: "reset_all", element: btn,
      label: label,
      readValue: function () { return store ? store.snapshot() : null; },
      applyTestStep: function () {
        resetAll();
        if (typeof opts.onReset === "function") opts.onReset();
      }
    });
    return btn;
  }

  function predictVerify(target, opts) {
    ensureStyles();
    var el = resolveEl(target);
    if (!el) return null;
    opts = opts || {};
    var label = opts.label || "猜测与验证";
    var tol = opts.tolerance !== undefined ? Number(opts.tolerance) : 0.25;
    var checkedCount = 0;

    var box = document.createElement("div");
    box.className = "ms-ctrl ms-predict-box";
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ms-btn ms-btn-primary";
    btn.textContent = opts.buttonText || "验证我的预测";
    var resultEl = document.createElement("div");
    resultEl.className = "ms-predict-result";
    box.appendChild(btn);
    box.appendChild(resultEl);

    function evaluate() {
      checkedCount += 1;
      var pred = typeof opts.getPrediction === "function" ? opts.getPrediction() : null;
      var truth = typeof opts.getTruth === "function" ? opts.getTruth() : null;
      var matched = false;
      if (typeof pred === "number" && typeof truth === "number") {
        matched = Math.abs(pred - truth) <= tol;
      } else {
        matched = String(pred) === String(truth);
      }
      resultEl.style.display = "block";
      resultEl.className = "ms-predict-result " + (matched ? "ms-predict-ok" : "ms-predict-diff");
      if (guardianView && typeof opts.format === "function") {
        resultEl.textContent = opts.format(pred, truth, matched);
      } else {
        resultEl.textContent = matched
          ? "你的预测与观察结果一致。"
          : "预测与观察结果不同，请再比较一次。";
      }
      return { matched: matched, pred: pred, truth: truth };
    }

    btn.addEventListener("click", evaluate);
    onResetAll(function () {
      checkedCount = 0;
      resultEl.style.display = "none";
      resultEl.textContent = "";
    });

    el.innerHTML = "";
    el.appendChild(box);

    registerControl({
      id: opts.id || "predict_verify",
      kind: "predict_verify", element: btn,
      label: label,
      readValue: function () { return checkedCount; },
      applyTestStep: evaluate
    });
    return { element: box, verify: evaluate };
  }

  function svgClientToLocal(svgRoot, clientX, clientY) {
    if (svgRoot && typeof svgRoot.getScreenCTM === "function") {
      var ctm = svgRoot.getScreenCTM();
      if (ctm && typeof ctm.inverse === "function") {
        var pt = svgRoot.createSVGPoint();
        pt.x = clientX;
        pt.y = clientY;
        var loc = pt.matrixTransform(ctm.inverse());
        return { x: loc.x, y: loc.y };
      }
    }
    var rect = svgRoot.getBoundingClientRect();
    return { x: clientX - rect.left, y: clientY - rect.top };
  }

  function bindDrag(el, opts) {
    var node = resolveEl(el);
    if (!node) return null;
    opts = opts || {};
    if (opts.register !== false) {
      var id = opts.id || node.getAttribute("data-ms-control") || ("drag_" + (++_controlSeq));
      registerControl(Object.assign({}, opts, {
        id: id, kind: opts.kind || "drag_handle", element: node, label: opts.label || "拖拽对象"
      }));
    }
    if (node.__dragOptions) {
      Object.assign(node.__dragOptions, opts);
      return node;
    }
    node.__dragOptions = opts;
    var svgRoot = node.ownerSVGElement || node;
    var activePointer = null;

    node.style.cursor = opts.cursor || "grab";
    node.style.touchAction = "none";

    function emitFromEvent(evt) {
      var local = svgClientToLocal(svgRoot, evt.clientX, evt.clientY);
      var world = typeof opts.toWorld === "function" ? opts.toWorld(local.x, local.y) : local;
      if (opts.bounds) {
        if (opts.bounds.x) world.x = clamp(world.x, opts.bounds.x[0], opts.bounds.x[1]);
        if (opts.bounds.y) world.y = clamp(world.y, opts.bounds.y[0], opts.bounds.y[1]);
      }
      if (opts.axis === "x" && opts.snapPoints) {
        world.x = applySnap(world.x, opts.snapPoints, opts.snapThreshold);
      } else if (opts.axis === "y" && opts.snapPoints) {
        world.y = applySnap(world.y, opts.snapPoints, opts.snapThreshold);
      }
      if (typeof opts.onDrag === "function") opts.onDrag(world, local);
    }

    node.addEventListener("pointerdown", function (evt) {
      if (activePointer !== null || evt.button !== 0) return;
      activePointer = evt.pointerId;
      node.style.cursor = "grabbing";
      if (typeof node.setPointerCapture === "function") {
        try { node.setPointerCapture(evt.pointerId); } catch (_) {}
      }
      evt.preventDefault();
      emitFromEvent(evt);
    });

    node.addEventListener("pointermove", function (evt) {
      if (activePointer !== evt.pointerId) return;
      evt.preventDefault();
      emitFromEvent(evt);
    });

    function endDrag(evt) {
      if (activePointer !== evt.pointerId) return;
      activePointer = null;
      node.style.cursor = opts.cursor || "grab";
      if (typeof node.releasePointerCapture === "function") {
        try { node.releasePointerCapture(evt.pointerId); } catch (_) {}
      }
    }
    node.addEventListener("pointerup", endDrag);
    node.addEventListener("pointercancel", endDrag);
    node.addEventListener("lostpointercapture", endDrag);

    return node;
  }

  function bindHotspots(container, selector, opts) {
    var root = resolveEl(container);
    if (!root) return [];
    opts = opts || {};
    var activeClass = opts.activeClass || "ms-hotspot-active";
    var nodes = Array.prototype.slice.call(root.querySelectorAll(selector || "[data-hotspot]"));
    var selectedId = null;

    onResetAll(function () {
      selectedId = null;
      nodes.forEach(function (node) { node.classList.remove(activeClass); });
    });

    function selectNode(node) {
      nodes.forEach(function (n) { n.classList.remove(activeClass); });
      node.classList.add(activeClass);
      selectedId = node.getAttribute("data-hotspot") || node.id || node.textContent.trim();
      if (typeof opts.onSelect === "function") opts.onSelect(selectedId, node);
    }

    nodes.forEach(function (node) {
      node.style.cursor = "pointer";
      node.addEventListener("click", function () { selectNode(node); });
    });

    if (nodes.length > 0) {
      registerControl({
        id: opts.id || "hotspot_select",
        kind: "hotspot_select", element: nodes[0],
        label: opts.label || "热点区域探索",
        readValue: function () { return selectedId; },
        applyTestStep: function () {
          var idx = 0;
          if (selectedId !== null) {
            for (var i = 0; i < nodes.length; i++) {
              var nid = nodes[i].getAttribute("data-hotspot") || nodes[i].id || nodes[i].textContent.trim();
              if (nid === selectedId) { idx = (i + 1) % nodes.length; break; }
            }
          }
          selectNode(nodes[idx]);
        }
      });
    }
    return nodes;
  }

  global.MathStageReactive = Object.freeze({
    createStore: createStore,
    slider: slider,
    toggle: toggle,
    stepper: stepper,
    playback: playback,
    presetButtons: presetButtons,
    resetButton: resetButton,
    predictVerify: predictVerify,
    bindDrag: bindDrag,
    bindHotspots: bindHotspots,
    registerControl: registerControl,
    clearControls: clearControls,
    onResetAll: onResetAll,
    resetAll: resetAll
  });
})(typeof window !== "undefined" ? window : globalThis);
