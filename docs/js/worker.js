/*
 * Mesh worker: keeps the track and the DEM, builds previews and STL exports
 * off the main thread so the sliders stay responsive.
 *
 * Messages in:  {type: 'track', lonlat} | {type: 'dem', dem}
 *               {type: 'build', id, purpose: 'preview' | 'export' | 'detail', params, grid, detail?}
 * Messages out: {type: 'preview' | 'export' | 'detail', id, ...} | {type: 'error', id, purpose, message}
 */
import { Relief } from './relief.js';

const MANIFOLD_URL = 'https://cdn.jsdelivr.net/npm/manifold-3d@4.0.0/manifold.js';
let manifold = null;

/** Manifold WebAssembly module (boolean operations), downloaded on first use. */
function getManifold() {
    manifold ??= import(MANIFOLD_URL)
        .then(m => m.default())
        .then(wasm => { wasm.setup(); return wasm; })
        .catch(err => {
            manifold = null;  // retry on the next build
            throw new Error(`Could not load the Manifold library needed for the route cut (${err.message})`);
        });
    return manifold;
}

let track = null;
let dem = null;

function bodiesOf(model) {
    return [model.terrain, model.route, model.frame, model.pillars].filter(Boolean);
}

self.onmessage = async ({ data: msg }) => {
    if (msg.type === 'track') { track = msg.lonlat; return; }
    if (msg.type === 'dem') { dem = msg.dem; return; }
    if (msg.type !== 'build') return;

    const t0 = performance.now();
    try {
        if (!track || !dem) throw new Error('Load a GPX track and a DEM first');
        const wasm = msg.params.route_mode === 'cut' ? await getManifold() : null;
        const model = Relief.buildModel(track, dem, msg.params, msg.grid, wasm, msg.detail);
        const bodies = bodiesOf(model);
        const faces = bodies.reduce((s, b) => s + b.faces.length / 3, 0);
        const seconds = +((performance.now() - t0) / 1000).toFixed(2);

        if (msg.purpose === 'detail') {
            self.postMessage({
                type: 'detail', id: msg.id, terrain: model.terrain, route: model.route,
                center: model.center, size: msg.detail.size, grid: msg.grid, seconds,
            }, bodies.flatMap(b => [b.vertices.buffer, b.faces.buffer]));
        } else if (msg.purpose === 'preview') {
            const transfer = bodies.flatMap(b => [b.vertices.buffer, b.faces.buffer]);
            self.postMessage({
                type: 'preview', id: msg.id, terrain: model.terrain, route: model.route, frame: model.frame, pillars: model.pillars,
                dimensions: [model.width, model.height], faces, seconds, pieces: model.pieces, grid: msg.grid,
                lowpoly: msg.params.surface_style === 'lowpoly',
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
