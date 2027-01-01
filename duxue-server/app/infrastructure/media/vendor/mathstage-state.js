// The author declares controls once. Only the local verifier reads geometry.
(function (manifest) {
  'use strict';
  function parameters() {
    const values = Object.create(null);
    const seen = new Set();
    for (const input of document.querySelectorAll('input[type="range"],input[type="number"]')) {
      const key = input.dataset.dxParam;
      if (!key || !Object.prototype.hasOwnProperty.call(manifest.controls, key)) continue;
      if (seen.has(key)) { delete values[key]; continue; }
      seen.add(key);
      const { min, max } = manifest.controls[key];
      const n = input.valueAsNumber;
      if (Number.isFinite(n) && n >= min && n <= max) values[key] = n;
    }
    return values;
  }
  function observations() {
    const values = Object.create(null);
    const seen = new Set();
    for (const el of document.querySelectorAll('[data-dx-output]')) {
      const key = el.dataset.dxOutput;
      if (!Object.prototype.hasOwnProperty.call(manifest.outputs, key)) continue;
      if (seen.has(key)) { delete values[key]; continue; }
      seen.add(key);
      if (el.checkVisibility
          ? !el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true})
          : !el.getClientRects().length || getComputedStyle(el).visibility !== 'visible') continue;
      const text = el.textContent.trim();
      if (text === '未定义' || text === 'undefined') values[key] = null;
      else if (/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(text) &&
               Math.abs(Number(text)) <= 1e12) values[key] = Number(text);
    }
    return values;
  }
  function orbitGeometry() {
    const root = document.querySelector('svg[data-dx-model="orbit"]');
    function unique(selector) {
      const matches = root?.querySelectorAll(selector);
      return matches?.length === 1 ? matches[0] : null;
    }
    const axis = unique('line[data-dx-axis]');
    const sun = unique('circle[data-dx-sun]');
    const earth = unique('circle[data-dx-earth]');
    function point(el, x, y) {
      if (!el || !el.getClientRects().length) return null;
      const style = getComputedStyle(el);
      const matrix = el.getScreenCTM();
      if (!matrix || style.visibility !== 'visible' || Number(style.opacity) === 0) return null;
      if (el === axis && (style.stroke === 'none' || parseFloat(style.strokeWidth) === 0 || Number(style.strokeOpacity) === 0)) return null;
      if (el !== axis && (el.r.animVal.value <= 0 || (style.fill === 'none' && style.stroke === 'none'))) return null;
      for (let parent = el.parentElement; parent; parent = parent.parentElement) {
        if (Number(getComputedStyle(parent).opacity) === 0) return null;
      }
      const p = new DOMPoint(el[x].animVal.value, el[y].animVal.value).matrixTransform(matrix);
      return [p.x, p.y];
    }
    return { south: point(axis,'x1','y1'), north: point(axis,'x2','y2'),
      earth: point(earth,'cx','cy'), sun: point(sun,'cx','cy') };
  }
  function read(scope) {
    const snapshot = manifest.outputs
      ? {version: 2, parameters: parameters(), observations: observations()}
      : {version: 1, parameters: parameters()};
    const shell = window.MathStageShell?.readValues?.();
    if (shell) {
      snapshot.version = 2;
      snapshot.parameters = {...shell.parameters, ...snapshot.parameters};
      snapshot.observations = {...shell.observations, ...snapshot.observations};
    }
    if (scope === "parameters") {
      const position = window.MathStageShell?.teachingPosition?.() || {};
      return {...snapshot, ...position};
    }
    return { ...snapshot,
      orbit: manifest.orbit ? orbitGeometry() : null,
      scene: scope !== 'orbit' && typeof window.__MATHSTAGE_SCENE_STATE__ === 'function'
        ? window.__MATHSTAGE_SCENE_STATE__() : null };
  }
  Object.defineProperty(window, '__DX_STAGE_STATE__', { value: read });
  window.addEventListener('message', e => {
    if (e.source !== window.parent || e.data?.type !== 'mathstage:read' || e.ports.length !== 1) return;
    const port = e.ports[0];
    try { port.postMessage(read("parameters")); }
    finally { port.close(); }
  });
})(__DX_MANIFEST__);
