// Opt-in controls for offline Three.js scenes. Keep the vendor constructor intact.
(function (T) {
  const _used = [];
  function _markUsed(name) {
    if (!_used.includes(name)) _used.push(name);
    window.__MATHSTAGE_3D_USED__ = _used.slice();
  }
  function createRenderer(options = {}) {
    _markUsed('MathStage3D.createRenderer');
    // The sandbox samples the canvas asynchronously after user interactions.
    const renderer = new T.WebGLRenderer({
      antialias: true, preserveDrawingBuffer: true, ...options
    });
    renderer.domElement.style.touchAction = 'none';
    return renderer;
  }

  function orbit(renderer, camera, draw, target = new T.Vector3()) {
    _markUsed('MathStage3D.orbit');
    const canvas = renderer.domElement;
    const initial = camera.position.clone();
    const angles = new T.Spherical();
    let drag = null;

    function render() {
      camera.lookAt(target);
      draw();
    }
    function end(event) {
      if (!drag || (event && event.pointerId !== drag.id)) return;
      const id = drag.id;
      drag = null;
      if (canvas.hasPointerCapture(id)) canvas.releasePointerCapture(id);
    }
    function start(event) {
      if (drag || event.button !== 0) return;
      canvas.setPointerCapture(event.pointerId);
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY };
      angles.setFromVector3(camera.position.clone().sub(target));
    }
    function move(event) {
      if (!drag || event.pointerId !== drag.id) return;
      const scale = Math.PI / Math.max(1, canvas.clientHeight);
      angles.theta -= (event.clientX - drag.x) * scale;
      angles.phi -= (event.clientY - drag.y) * scale;
      angles.makeSafe();
      drag.x = event.clientX;
      drag.y = event.clientY;
      camera.position.setFromSpherical(angles).add(target);
      render();
    }
    const events = { pointerdown: start, pointermove: move, pointerup: end,
      pointercancel: end, lostpointercapture: end };
    for (const [name, fn] of Object.entries(events)) canvas.addEventListener(name, fn);
    render();
    return {
      reset() {
        end();
        camera.position.copy(initial);
        render();
      },
      dispose() {
        end();
        for (const [name, fn] of Object.entries(events)) canvas.removeEventListener(name, fn);
      }
    };
  }
  // Deterministic right-handed hinge folding tree for cube/box nets in y=0 plane.
  // Each node: { id, gx, gy, parent?: id, mesh: THREE.Object3D } with grid step `size` (default 1).
  function createFoldTree(root, nodes, size = 1) {
    _markUsed('MathStage3D.createFoldTree');
    const byId = Object.create(null);
    const hinges = [];
    for (const n of nodes) {
      const holder = new T.Group();
      if (n.mesh) holder.add(n.mesh);
      byId[n.id] = { node: n, holder, pivot: null, axis: null, sign: 0 };
    }
    for (const n of nodes) {
      const entry = byId[n.id];
      if (!n.parent || !byId[n.parent]) {
        entry.holder.position.set((n.gx || 0) * size, 0, (n.gy || 0) * size);
        root.add(entry.holder);
        continue;
      }
      const pEntry = byId[n.parent];
      const dx = (n.gx || 0) - (pEntry.node.gx || 0);
      const dz = (n.gy || 0) - (pEntry.node.gy || 0);
      const pivot = new T.Group();
      pivot.position.set((dx * size) / 2, 0, (dz * size) / 2);
      entry.holder.position.set((dx * size) / 2, 0, (dz * size) / 2);
      pivot.add(entry.holder);
      pEntry.holder.add(pivot);
      entry.pivot = pivot;
      if (Math.abs(dx) >= Math.abs(dz)) {
        entry.axis = 'z';
        entry.sign = dx >= 0 ? 1 : -1;
      } else {
        entry.axis = 'x';
        entry.sign = dz >= 0 ? -1 : 1;
      }
      hinges.push(entry);
    }
    return {
      setFold(t) {
        const clamped = Math.max(0, Math.min(1, Number(t) || 0));
        const angle = clamped * (Math.PI / 2);
        for (const h of hinges) {
          h.pivot.rotation[h.axis] = h.sign * angle;
        }
      },
      nodes: byId,
    };
  }

  // Exact double-cone x^2+z^2=(y*tan(alpha))^2 intersected with plane through (0,h,0)
  // rotated around +x by +beta (plane normal (0, cos(beta), sin(beta))).
  // Returns { type, eccentricity, planeRotationX, branches: Array<Array<[x,y,z]>> }.
  function conicSection(opts = {}) {
    _markUsed('MathStage3D.conicSection');
    const alpha = Math.max(0.12, Math.min(1.35, Number(opts.alphaRad ?? Math.PI / 6)));
    const beta = Math.max(0, Math.min(Math.PI / 2, Number(opts.betaRad ?? 0)));
    const h = Number(opts.h ?? 1.2);
    const H = Math.max(0.5, Number(opts.halfHeight ?? 3.2));
    const samples = Math.max(120, Math.min(720, Number(opts.samples ?? 360)));
    const tanA = Math.tan(alpha);
    const cosB = Math.cos(beta);
    const sinB = Math.sin(beta);
    const e = Math.sin(beta) / Math.cos(alpha);
    const eps = 1e-3;
    let type = 'ellipse';
    if (Math.abs(beta) < eps) type = 'circle';
    else if (Math.abs(e - 1) < 0.015) type = 'parabola';
    else if (e > 1) type = 'hyperbola';

    const branches = [];
    let cur = [];
    function flush() {
      if (cur.length >= 2) branches.push(cur);
      cur = [];
    }
    if (Math.abs(cosB) < 1e-5) {
      // Vertical plane z = 0? Use z = d = h (offset along z) when beta == 90 deg -> x^2 + d^2 = (y*tanA)^2
      const d = Math.abs(h) < 1e-4 ? 0.6 : h;
      for (const sgn of [1, -1]) {
        const br = [];
        for (let i = 0; i <= samples / 2; i++) {
          const t = -1 + (2 * i) / (samples / 2);
          const x = t * H * tanA;
          const y = sgn * Math.sqrt(x * x + d * d) / tanA;
          if (Math.abs(y) <= H) br.push([x, y, d]);
        }
        if (br.length >= 2) branches.push(br);
      }
      return { type: 'hyperbola', eccentricity: e, planeRotationX: beta, branches };
    }
    for (let i = 0; i <= samples; i++) {
      const phi = (i / samples) * Math.PI * 2;
      const denom = cosB + tanA * sinB * Math.sin(phi);
      if (Math.abs(denom) < 1e-4) {
        flush();
        continue;
      }
      const y = (h * cosB) / denom;
      if (!Number.isFinite(y) || Math.abs(y) > H) {
        flush();
        continue;
      }
      const r = y * tanA;
      cur.push([r * Math.cos(phi), y, r * Math.sin(phi)]);
    }
    flush();
    return { type, eccentricity: e, planeRotationX: beta, branches };
  }

  // Deterministic right-handed Earth-Sun geometry frame (+y ecliptic north, CCW orbit from +y).
  // north = [sin(eps), cos(eps), 0] (fixed axial tilt toward +x), lambdaDeg: 0=vernal, 90=summer, 180=autumn, 270=winter.
  // earthPos = [-R*sin(lam), 0, -R*cos(lam)], sunDir (Earth->Sun) = [sin(lam), 0, cos(lam)].
  // dusk = normalize(north x sunDir) (day->night), dawn = normalize(sunDir x north) (night->day).
  function earthSunFrame(opts = {}) {
    _markUsed('MathStage3D.earthSunFrame');
    const epsDeg = Math.max(0, Math.min(89, Number(opts.obliquityDeg ?? 23.44)));
    const eps = (epsDeg * Math.PI) / 180;
    const lamDeg = ((Number(opts.lambdaDeg ?? 0) % 360) + 360) % 360;
    const lam = (lamDeg * Math.PI) / 180;
    const R = Math.max(0.5, Number(opts.orbitRadius ?? 6));

    const north = new T.Vector3(Math.sin(eps), Math.cos(eps), 0).normalize();
    const earthPos = new T.Vector3(-R * Math.sin(lam), 0, -R * Math.cos(lam));
    const sunDir = new T.Vector3(Math.sin(lam), 0, Math.cos(lam)).normalize();
    const dusk = new T.Vector3().crossVectors(north, sunDir).normalize();
    const dawn = dusk.clone().negate();

    const sinDec = Math.max(-1, Math.min(1, north.dot(sunDir)));
    const declinationRad = Math.asin(sinDec);
    const declinationDeg = (declinationRad * 180) / Math.PI;
    const polarCircleLatDeg = 90 - Math.abs(declinationDeg);

    function dayLengthHours(latDeg) {
      const phi = (Math.max(-90, Math.min(90, Number(latDeg) || 0)) * Math.PI) / 180;
      if (Math.abs(declinationRad) < 1e-6) return 12;
      if (Math.abs(phi) >= Math.PI / 2 - 1e-6) {
        return phi * declinationRad > 0 ? 24 : 0;
      }
      const cosH0 = -Math.tan(phi) * Math.tan(declinationRad);
      if (cosH0 <= -1) return 24;
      if (cosH0 >= 1) return 0;
      return (24 / Math.PI) * Math.acos(cosH0);
    }

    return {
      obliquityDeg: epsDeg,
      lambdaDeg: lamDeg,
      north: [north.x, north.y, north.z],
      earthPos: [earthPos.x, earthPos.y, earthPos.z],
      sunDir: [sunDir.x, sunDir.y, sunDir.z],
      dawn: [dawn.x, dawn.y, dawn.z],
      dusk: [dusk.x, dusk.y, dusk.z],
      declinationDeg,
      polarCircleLatDeg,
      dayLengthHours,
    };
  }

  window.MathStage3D = Object.freeze({ createRenderer, orbit, createFoldTree, conicSection, earthSunFrame });
})(window.THREE);
