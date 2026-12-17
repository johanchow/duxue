import { useEffect, useState } from 'react';
export function GlassRim() {
  const [map, setMap] = useState('');
  useEffect(() => {
    const surface = document.createElement('canvas');
    surface.width = 1000;
    surface.height = 68;
    const ctx = surface.getContext('2d');
    if (!ctx) return;
    const field = ctx.createImageData(1000, 68);
    for (let y = 0; y < 68; y++)
      for (let x = 0; x < 1000; x++) {
        const dx = x - Math.min(966, Math.max(34, x)),
          dy = y - 34;
        const r = Math.hypot(dx, dy);
        const bend = (127 * Math.min(1, Math.max(0, (r - 22) / 12)) ** 2) / (r || 1);
        field.data.set([128 - dx * bend, 128 - dy * bend, 0, 255], (y * 1000 + x) * 4);
      }
    ctx.putImageData(field, 0, 0);
    setMap(surface.toDataURL());
  }, []);
  return (
    <svg width="0" height="0" aria-hidden="true" style={{ position: 'absolute' }}>
      <filter id="glass-rim" x="0" y="0" width="100%" height="100%" colorInterpolationFilters="sRGB">
        {map && (
          <>
            <feImage href={map} width="100%" height="100%" preserveAspectRatio="none" result="map" />
            <feDisplacementMap
              in="SourceGraphic"
              in2="map"
              scale="32"
              xChannelSelector="R"
              yChannelSelector="G"
            />
          </>
        )}
      </filter>
    </svg>
  );
}
