/*
 * Mesh worker: keeps the track and the DEM, builds previews and STL exports
 * off the main thread so the sliders stay responsive.
 *
 * Messages in:  {type: 'track', lonlat} | {type: 'dem', dem}
 *               {type: 'build', id, purpose: 'preview' | 'export', params, grid}
 * Messages out: {type: 'preview', id, ...} | {type: 'export', id, ...} | {type: 'error', id, purpose, message}
 */
'use strict';

importScripts('https://cdn.jsdelivr.net/npm/proj4@2.23.0/dist/proj4.js', 'relief.js');

let track = null;
let dem = null;

function bodiesOf(model) {
    return [model.terrain, model.route, model.frame].filter(Boolean);
}

self.onmessage = ({ data: msg }) => {
    if (msg.type === 'track') { track = msg.lonlat; return; }
    if (msg.type === 'dem') { dem = msg.dem; return; }
    if (msg.type !== 'build') return;

    const t0 = performance.now();
    try {
        if (!track || !dem) throw new Error('Load a GPX track and a DEM first');
        const model = Relief.buildModel(track, dem, msg.params, msg.grid);
        const bodies = bodiesOf(model);
        const faces = bodies.reduce((s, b) => s + b.faces.length / 3, 0);
        const seconds = +((performance.now() - t0) / 1000).toFixed(2);

        if (msg.purpose === 'preview') {
            const transfer = bodies.flatMap(b => [b.vertices.buffer, b.faces.buffer]);
            self.postMessage({
                type: 'preview', id: msg.id, terrain: model.terrain, route: model.route, frame: model.frame,
                dimensions: [model.width, model.height], faces, seconds,
            }, transfer);
        } else {
            const checks = bodies.map(Relief.checkClosed);
            const stl = Relief.toStl(bodies);
            self.postMessage({
                type: 'export', id: msg.id, stl, faces,
                watertight: checks.every(c => c.watertight && c.volume > 0),
                seconds: +((performance.now() - t0) / 1000).toFixed(2),
            }, [stl]);
        }
    } catch (err) {
        self.postMessage({ type: 'error', id: msg.id, purpose: msg.purpose, message: err.message || String(err) });
    }
};
