// Opt-in controls for offline Three.js scenes. Keep the vendor constructor intact.
(function (T) {
  function createRenderer(options = {}) {
    // The sandbox samples the canvas asynchronously after user interactions.
    const renderer = new T.WebGLRenderer({
      antialias: true, preserveDrawingBuffer: true, ...options
    });
    renderer.domElement.style.touchAction = 'none';
    return renderer;
  }

  function orbit(renderer, camera, draw, target = new T.Vector3()) {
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
  window.MathStage3D = Object.freeze({ createRenderer, orbit });
})(window.THREE);
