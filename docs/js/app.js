/*
 * GPX Route Creator, static web version (GitHub Pages).
 * UI, 3D viewer and file handling; meshes are built in js/worker.js.
 */
import { parseGpx, readDem } from './inputs.js';

const overlay = document.getElementById('view-overlay');
const overlayHtml = overlay.innerHTML;
if (typeof THREE === 'undefined' || typeof THREE.OrbitControls === 'undefined') {
    overlay.textContent = 'Three.js could not be loaded from the CDN. Check your internet connection and reload.';
    overlay.classList.add('error');
    throw new Error('Three.js not loaded');
}

// ---------- Parameters (defaults from parameter.py) ----------
const DEFAULTS = {
    model_shape: 'rect',
    max_dimension_mm: 200,
    margin_km: 3,
    base_mm: 5,
    relief_mm: 12,
    vertical_exaggeration: 1.5,
    sea_level_m: 0,
    surface_style: 'smooth',
    route_profile: 'round',
    route_width_mm: 1.2,
    route_height_mm: 1.0,
    route_sample_step_m: 80,
    frame_width_mm: 0,
    frame_height_mm: 3,
    shell_mode: 'solid',
    shell_mm: 1.6,
    pillar_diameter_mm: 3,
    pillar_spacing_mm: 25,
    route_mode: 'raised',
    route_smooth_m: 100,
    max_grid: 700,
};
// The main view uses the grid capped at this; above it only the detail inset follows the grid
const PREVIEW_MAX_GRID = 500;
const previewGrid = () => Math.min(params.max_grid, PREVIEW_MAX_GRID);
const STORAGE_KEY = 'gpx-route-creator.params';

const PARAM_SECTIONS = [
    { title: 'Model', params: [
        { key: 'model_shape', type: 'switch', label: 'Shape',
          options: [['rect', '▭ Rectangular'], ['round', '● Round']],
          hint: 'Round: disc centred on the track, covering the whole track plus the margin.' },
        { key: 'max_dimension_mm', label: 'Max dimension', unit: 'mm', min: 50, max: 1000, step: 10, dec: 0 },
        { key: 'margin_km', label: 'Margin', unit: 'km', min: 0, max: 50, step: 0.5, dec: 1 },
        { key: 'base_mm', label: 'Base thickness', unit: 'mm', min: 1, max: 20, step: 0.5, dec: 1 },
        { key: 'shell_mode', type: 'switch', label: 'Body',
          options: [['solid', '■ Solid'], ['hollow', '□ Hollow']],
          hint: 'Hollow: shell open from below, uses much less material. Put a light underneath for a glow effect. The frame stays solid.' },
        { key: 'shell_mm', label: 'Shell thickness', unit: 'mm', min: 0.8, max: 5, step: 0.1, dec: 1,
          hint: 'Measured perpendicular to the surface. About 1–2 mm of white or translucent filament lets light through.' },
        { key: 'pillar_diameter_mm', label: 'Pillar diameter', unit: 'mm', min: 0, max: 8, step: 0.5, dec: 1,
          hint: 'Pillars under the hollow body, so it stands on a flat surface. Every island cut out by the track gets at least one. 0 = no pillars.' },
        { key: 'pillar_spacing_mm', label: 'Pillar spacing', unit: 'mm', min: 5, max: 100, step: 5, dec: 0 },
    ]},
    { title: 'Relief', params: [
        { key: 'relief_mm', label: 'Relief', unit: 'mm', min: 1, max: 50, step: 1, dec: 0 },
        { key: 'vertical_exaggeration', label: 'Vertical exaggeration', unit: '×', min: 1, max: 5, step: 0.1, dec: 1 },
        { key: 'sea_level_m', label: 'Sea level', unit: 'm', min: -100, max: 100, step: 1, dec: 0 },
        { key: 'surface_style', type: 'switch', label: 'Surface',
          options: [['smooth', '◠ Smooth'], ['lowpoly', '◆ Low poly']],
          hint: 'Low poly: big flat facets on an irregular triangulation, like folded paper. The Grid sets the number of facets across the model (try 30–80).' },
    ]},
    { title: 'Route', params: [
        { key: 'route_mode', type: 'switch', label: 'Route',
          options: [['raised', '▲ Raised'], ['cut', '✂ Cut through']],
          hint: 'Raised: solid centred on the surface (half above, half below), merged by the slicer. Cut through: slot over the whole height of the terrain, so light shines through. A track that crosses itself cuts out islands, which become separate pieces.' },
        { key: 'route_profile', type: 'switch', label: 'Profile',
          options: [['round', '● Round'], ['rect', '■ Rectangular']],
          hint: 'Cross-section of the raised route.' },
        { key: 'route_width_mm', label: 'Route width', unit: 'mm', min: 0.1, max: 5, step: 0.1, dec: 1 },
        { key: 'route_height_mm', label: 'Route height', unit: 'mm', min: 0.1, max: 5, step: 0.1, dec: 1 },
        { key: 'route_smooth_m', label: 'Route smoothing', unit: 'm', min: 0, max: 1000, step: 10, dec: 0,
          hint: 'Gaussian smoothing along the track: removes GPS noise and rounds the corners. 0 = off.' },
        { key: 'route_sample_step_m', label: 'Route sample step', unit: 'm', min: 10, max: 500, step: 10, dec: 0 },
    ]},
    { title: 'Frame', params: [
        { key: 'frame_width_mm', label: 'Frame width', unit: 'mm', min: 0, max: 20, step: 0.5, dec: 1,
          hint: '0 = no frame. The frame stays inside the max dimension; the terrain shrinks to fit.' },
        { key: 'frame_height_mm', label: 'Frame height', unit: 'mm', min: 0, max: 40, step: 0.5, dec: 1,
          hint: 'Measured above the top of the base plate.' },
    ]},
    { title: 'Resolution', params: [
        { key: 'max_grid', label: 'Grid', unit: 'cells', min: 20, max: 1500, step: 10, dec: 0,
          hint: 'Grid cells along the longest side, used by the export. The 3D view follows it up to 500; above that, the inset in the corner shows a small patch at full resolution (double-click the model to move it).' },
    ]},
];

const SPECS = Object.fromEntries(PARAM_SECTIONS.flatMap(s => s.params).map(p => [p.key, p]));

function loadParams() {
    const params = { ...DEFAULTS };
    try {
        const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
        for (const [key, value] of Object.entries(saved)) {
            const spec = SPECS[key];
            if (!spec) continue;
            if (spec.type === 'switch') {
                if (spec.options.some(([v]) => v === value)) params[key] = value;
            } else if (Number.isFinite(value) && value >= spec.min && value <= spec.max) {
                params[key] = value;
            }
        }
    } catch { /* ignore unreadable storage */ }
    return params;
}

const params = loadParams();
const controlsByKey = {};

function saveParams() {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(params)); } catch { /* storage may be disabled */ }
}

function buildParams() {
    const root = document.getElementById('params');
    for (const section of PARAM_SECTIONS) {
        const sec = document.createElement('div');
        sec.className = 'param-section';
        sec.innerHTML = `<h3>${section.title}</h3>`;
        for (const p of section.params) {
            const el = document.createElement('div');
            el.className = 'param';
            el.id = `param-${p.key}`;
            sec.appendChild(el);
            if (p.type === 'switch') buildSwitch(el, p); else buildSlider(el, p);
        }
        root.appendChild(sec);
    }
}

function buildSlider(el, p) {
    el.innerHTML = `
        <div class="param-head">
            <label for="p-${p.key}">${p.label}</label>
            <span class="value"></span>
        </div>
        <input type="range" id="p-${p.key}" min="${p.min}" max="${p.max}" step="${p.step}">
        ${p.hint ? `<div class="param-hint">${p.hint}</div>` : ''}`;
    const input = el.querySelector('input');
    const valueEl = el.querySelector('.value');
    const set = value => {
        input.value = value;
        valueEl.textContent = `${Number(value).toFixed(p.dec)} ${p.unit}`;
        onParamChange(p.key, value);
    };
    input.addEventListener('input', () => {
        set(input.value);
        setParam(p.key, parseFloat(input.value));
    });
    controlsByKey[p.key] = set;
}

function buildSwitch(el, p) {
    el.innerHTML = `
        <div class="param-head"><label>${p.label}</label></div>
        <div class="switch">${p.options.map(([v, text]) =>
            `<button type="button" data-value="${v}">${text}</button>`).join('')}</div>
        ${p.hint ? `<div class="param-hint">${p.hint}</div>` : ''}`;
    const buttons = el.querySelectorAll('button');
    const set = value => {
        buttons.forEach(b => b.classList.toggle('active', b.dataset.value === value));
        onParamChange(p.key, value);
    };
    buttons.forEach(b => b.addEventListener('click', () => {
        if (b.classList.contains('active')) return;
        set(b.dataset.value);
        setParam(p.key, b.dataset.value);
    }));
    controlsByKey[p.key] = set;
}

function setEnabled(key, enabled) {
    const el = document.getElementById(`param-${key}`);
    el.classList.toggle('disabled', !enabled);
    el.querySelectorAll('input, button').forEach(c => { c.disabled = !enabled; });
}

// Labels and enabled state that depend on another parameter's value
const currentParams = {};
function onParamChange(key, value) {
    currentParams[key] = value;
    if (key === 'route_profile' || key === 'route_mode') {
        const round = currentParams.route_profile === 'round';
        const cut = currentParams.route_mode === 'cut';
        document.querySelector('label[for="p-route_width_mm"]').textContent =
            cut ? 'Slot width' : round ? 'Route diameter' : 'Route width';
        setEnabled('route_profile', !cut);
        setEnabled('route_height_mm', !cut && !round);
    } else if (key === 'shell_mode' || key === 'pillar_diameter_mm') {
        const hollow = currentParams.shell_mode === 'hollow';
        setEnabled('shell_mm', hollow);
        setEnabled('pillar_diameter_mm', hollow);
        setEnabled('pillar_spacing_mm', hollow && parseFloat(currentParams.pillar_diameter_mm) > 0);
    } else if (key === 'model_shape') {
        document.querySelector('label[for="p-max_dimension_mm"]').textContent =
            value === 'round' ? 'Diameter' : 'Max dimension';
    } else if (key === 'frame_width_mm') {
        setEnabled('frame_height_mm', parseFloat(value) > 0);
    }
}

function setParam(key, value) {
    const oldGrid = previewGrid();
    params[key] = value;
    saveParams();
    if (key !== 'max_grid' || previewGrid() !== oldGrid) requestPreview();
    else requestDetail();  // above PREVIEW_MAX_GRID only the inset follows the grid
}

function showAllParams() {
    for (const [key, set] of Object.entries(controlsByKey)) set(params[key]);
}

document.getElementById('reset-params').addEventListener('click', () => {
    Object.assign(params, DEFAULTS);
    saveParams();
    showAllParams();
    requestPreview();
});

// ---------- 3D viewer ----------
const view = document.getElementById('view');
const canvas = document.getElementById('model-canvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setClearColor(0x15151f);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 10000);
const orbit = new THREE.OrbitControls(camera, canvas);
orbit.enableDamping = true;
orbit.dampingFactor = 0.08;

scene.add(new THREE.HemisphereLight(0xffffff, 0x303040, 0.3));
// Low north-west sun, as in cartographic hillshading
const sun = new THREE.DirectionalLight(0xffffff, 1.1);
sun.position.set(-1, 0.9, -0.5);
scene.add(sun);

const model = new THREE.Group();
model.rotation.x = -Math.PI / 2;  // model is Z-up, three.js is Y-up
scene.add(model);

const terrainMat = new THREE.MeshStandardMaterial({ color: 0xcdbfa8, roughness: 0.9, metalness: 0, side: THREE.DoubleSide });
const routeMat = new THREE.MeshStandardMaterial({ color: 0xff4040, roughness: 0.6, metalness: 0 });
const frameMat = new THREE.MeshStandardMaterial({ color: 0x8a8f99, roughness: 0.8, metalness: 0 });
const wireMat = new THREE.MeshBasicMaterial({ color: 0x223355, wireframe: true, transparent: true, opacity: 0.35 });

let terrainMesh = null, routeMesh = null, frameMesh = null, pillarMesh = null, wireMesh = null, grid = null;
let showWire = false;
let fittedSize = 0;

function resize() {
    const w = view.clientWidth, h = view.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(view);
resize();

function makeGeometry(body) {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(body.vertices, 3));
    g.setIndex(new THREE.BufferAttribute(body.faces, 1));
    g.computeVertexNormals();
    return g;
}

function disposeMesh(m) {
    if (!m) return;
    model.remove(m);
    if (m !== wireMesh) m.geometry.dispose();
}

function setModel(data) {
    disposeMesh(wireMesh); disposeMesh(terrainMesh); disposeMesh(routeMesh); disposeMesh(frameMesh); disposeMesh(pillarMesh);
    terrainMesh = routeMesh = frameMesh = pillarMesh = wireMesh = null;

    let terrainGeo = makeGeometry(data.terrain);
    if (data.lowpoly) {
        // Non-indexed so each facet gets its own flat normal, as it will print
        const indexed = terrainGeo;
        terrainGeo = indexed.toNonIndexed();
        indexed.dispose();
        terrainGeo.computeVertexNormals();
    }
    terrainMesh = new THREE.Mesh(terrainGeo, terrainMat);
    wireMesh = new THREE.Mesh(terrainGeo, wireMat);
    wireMesh.visible = showWire;
    model.add(terrainMesh, wireMesh);
    if (data.route) {
        routeMesh = new THREE.Mesh(makeGeometry(data.route), routeMat);
        model.add(routeMesh);
    }
    if (data.frame) {
        // Non-indexed so the frame's sharp edges get flat normals instead of smoothed ones
        const indexed = makeGeometry(data.frame);
        const frameGeo = indexed.toNonIndexed();
        indexed.dispose();
        frameGeo.computeVertexNormals();
        frameMesh = new THREE.Mesh(frameGeo, frameMat);
        model.add(frameMesh);
    }
    if (data.pillars) {
        pillarMesh = new THREE.Mesh(makeGeometry(data.pillars), frameMat);
        model.add(pillarMesh);
    }

    // Centre the footprint on the origin, base sitting on y=0
    const [w, h] = data.dimensions;
    model.position.set(-w / 2, 0, h / 2);

    const size = Math.max(w, h);
    if (grid) { scene.remove(grid); grid.geometry.dispose(); }
    grid = new THREE.GridHelper(size * 1.4, 14, 0x3a3a4a, 0x2a2a36);
    grid.position.y = -0.01;
    scene.add(grid);

    // Refit only on first load or when the model size changes a lot, so the user's view is kept
    if (!fittedSize || size / fittedSize > 1.3 || size / fittedSize < 0.77) fitCamera(size);
}

function fitCamera(size) {
    fittedSize = size;
    camera.near = size / 500;
    camera.far = size * 50;
    camera.updateProjectionMatrix();
    camera.position.set(0, size * 0.75, size * 0.95);
    orbit.target.set(0, 0, 0);
    orbit.update();
}

document.getElementById('reset-view').addEventListener('click', () => { if (fittedSize) fitCamera(fittedSize); });
document.getElementById('toggle-wireframe').addEventListener('click', e => {
    showWire = !showWire;
    if (wireMesh) wireMesh.visible = showWire;
    if (detailWire) detailWire.visible = showWire;
    e.currentTarget.classList.toggle('active', showWire);
});

// ---------- Full-resolution detail inset ----------
// A small square of terrain built at the export grid, shown in a corner when the export
// grid is finer than the preview. Click the model to move it.
const DETAIL_MM = 20;
const detailBox = document.getElementById('detail');
const detailCaption = document.getElementById('detail-caption');
const detailRenderer = new THREE.WebGLRenderer({ canvas: document.getElementById('detail-canvas'), antialias: true });
detailRenderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
detailRenderer.setClearColor(0x15151f);
detailRenderer.setSize(240, 240, false);

const detailScene = new THREE.Scene();
detailScene.add(new THREE.HemisphereLight(0xffffff, 0x303040, 0.3));
const detailSun = sun.clone();
detailScene.add(detailSun);
const detailCamera = new THREE.PerspectiveCamera(40, 1, DETAIL_MM / 200, DETAIL_MM * 50);
detailCamera.position.set(0, DETAIL_MM * 0.9, DETAIL_MM * 0.9);
const detailOrbit = new THREE.OrbitControls(detailCamera, detailRenderer.domElement);
detailOrbit.enableDamping = true;
detailOrbit.dampingFactor = 0.08;
const detailModel = new THREE.Group();
detailModel.rotation.x = -Math.PI / 2;
detailScene.add(detailModel);

let detailWire = null, detailMarker = null;
let detailCenter = null;  // mm in model coordinates; null = middle of the track
let showDetail = true;

function detailWanted() {
    return showDetail && state.preview.hasMesh && params.max_grid > PREVIEW_MAX_GRID && params.surface_style !== 'lowpoly';
}

function setDetail(data) {
    for (const m of [...detailModel.children]) { detailModel.remove(m); if (m !== detailWire) m.geometry.dispose(); }
    const terrainGeo = makeGeometry(data.terrain);
    detailWire = new THREE.Mesh(terrainGeo, wireMat);
    detailWire.visible = showWire;
    detailModel.add(new THREE.Mesh(terrainGeo, terrainMat), detailWire);
    if (data.route) detailModel.add(new THREE.Mesh(makeGeometry(data.route), routeMat));

    // Patch centred on the origin; keep the user's viewing angle, follow the terrain height
    terrainGeo.computeBoundingBox();
    const box = terrainGeo.boundingBox;
    const c = box.getCenter(new THREE.Vector3());
    detailModel.position.set(-c.x, 0, c.y);
    const offset = detailCamera.position.clone().sub(detailOrbit.target);
    detailOrbit.target.set(0, box.max.z - 2, 0);
    detailCamera.position.copy(detailOrbit.target).add(offset);
    detailOrbit.update();

    // Yellow box on the main model showing where the patch is
    if (detailMarker) { model.remove(detailMarker); detailMarker.geometry.dispose(); }
    detailMarker = new THREE.Box3Helper(box.clone(), 0xffd040);
    model.add(detailMarker);
    detailCenter = data.center;
}

function requestDetail() {
    if (!detailWanted()) return;
    state.detail.pending = true;
    if (!state.detail.busy) sendDetail();
    render();
}

function sendDetail() {
    state.detail.pending = false;
    state.detail.busy = true;
    worker.postMessage({
        type: 'build', id: nextId++, purpose: 'detail', params: { ...params }, grid: params.max_grid,
        detail: { center: detailCenter, size: DETAIL_MM },
    });
}

document.getElementById('toggle-detail').addEventListener('click', e => {
    showDetail = !showDetail;
    e.currentTarget.classList.toggle('active', showDetail);
    requestDetail();
    render();
});

// A double-click on the model moves the patch there (a single click starts a rotation)
const raycaster = new THREE.Raycaster();
canvas.addEventListener('dblclick', e => {
    if (!terrainMesh || !detailWanted()) return;
    const r = canvas.getBoundingClientRect();
    raycaster.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1), camera);
    const hit = raycaster.intersectObjects([terrainMesh, routeMesh].filter(Boolean))[0];
    if (!hit) return;
    const p = model.worldToLocal(hit.point.clone());
    detailCenter = [p.x, p.y];
    requestDetail();
});

(function animate() {
    requestAnimationFrame(animate);
    orbit.update();
    renderer.render(scene, camera);
    if (!detailBox.hidden) {
        detailOrbit.update();
        detailRenderer.render(detailScene, detailCamera);
    }
})();

document.getElementById('toggle-side').addEventListener('click', () => {
    document.body.classList.toggle('side-collapsed');
});

// ---------- Worker ----------
const state = {
    gpx: { name: null, status: null, message: null },   // status: null | 'loading' | 'ok' | 'error'
    dem: { name: null, status: null, message: null },
    preview: { busy: false, pending: false, error: null, info: null, hasMesh: false },
    detail: { busy: false, pending: false, error: null, info: null },
    export: { state: 'idle' },
    workerError: null,
};
let nextId = 1;
let exportUrl = null;

const worker = new Worker(new URL('worker.js', import.meta.url), { type: 'module' });

worker.onerror = e => {
    state.workerError = `Processing engine failed to start (${e.message || 'check your internet connection'})`;
    state.preview.busy = false;
    if (state.export.state === 'running') state.export = { state: 'error', error: state.workerError };
    render();
};

worker.onmessage = ({ data }) => {
    if (data.type === 'preview' || (data.type === 'error' && data.purpose === 'preview')) {
        state.preview.busy = false;
        if (data.type === 'preview') {
            setModel(data);
            state.preview.hasMesh = true;
            state.preview.error = null;
            state.preview.info = { dimensions: data.dimensions, faces: data.faces, seconds: data.seconds, pieces: data.pieces, grid: data.grid, pillars: !!data.pillars };
        } else {
            state.preview.error = data.message;
        }
        if (state.preview.pending) sendPreview();
        else requestDetail();  // the patch follows the latest parameters
    } else if (data.type === 'detail' || (data.type === 'error' && data.purpose === 'detail')) {
        state.detail.busy = false;
        if (data.type === 'detail') {
            setDetail(data);
            state.detail.error = null;
            state.detail.info = { grid: data.grid, seconds: data.seconds };
        } else {
            state.detail.error = data.message;
        }
        if (state.detail.pending) sendDetail();
    } else if (data.type === 'export' || (data.type === 'error' && data.purpose === 'export')) {
        finishExport(data);
    }
    render();
};

function ready() {
    return state.gpx.status === 'ok' && state.dem.status === 'ok' && !state.workerError;
}

/** Rebuild the preview; rapid calls are coalesced into one build with the latest parameters. */
function requestPreview() {
    if (!ready()) return;
    state.preview.pending = true;
    if (!state.preview.busy) sendPreview();
    render();
}

function sendPreview() {
    state.preview.pending = false;
    state.preview.busy = true;
    worker.postMessage({ type: 'build', id: nextId++, purpose: 'preview', params: { ...params }, grid: previewGrid() });
}

// ---------- Files ----------
async function loadGpx(file) {
    state.gpx = { name: file.name, status: 'loading', message: null };
    render();
    try {
        const lonlat = parseGpx(await file.text());
        worker.postMessage({ type: 'track', lonlat });
        detailCenter = null;
        state.gpx = { name: file.name, status: 'ok', message: `${(lonlat.length / 2).toLocaleString()} points` };
        requestPreview();
    } catch (err) {
        state.gpx = { name: file.name, status: 'error', message: err.message };
    }
    render();
}

async function loadDem(file) {
    state.dem = { name: file.name, status: 'loading', message: null };
    render();
    try {
        const { dem, info } = await readDem(await file.arrayBuffer());
        worker.postMessage({ type: 'dem', dem }, [dem.data.buffer]);
        state.dem = { name: file.name, status: 'ok', message: info };
        requestPreview();
    } catch (err) {
        state.dem = { name: file.name, status: 'error', message: err.message };
    }
    render();
}

for (const [kind, load] of [['gpx', loadGpx], ['dem', loadDem]]) {
    const input = document.getElementById(`${kind}-upload`);
    document.getElementById(`${kind}-button`).addEventListener('click', () => input.click());
    input.addEventListener('change', () => {
        const file = input.files[0];
        input.value = '';
        if (file) load(file);
    });
}

// Drag and drop: .gpx files go to the track, anything else to the DEM
view.addEventListener('dragover', e => e.preventDefault());
view.addEventListener('drop', e => {
    e.preventDefault();
    for (const file of e.dataTransfer.files) {
        if (/\.gpx$/i.test(file.name)) loadGpx(file); else loadDem(file);
    }
});

// ---------- Export ----------
function stem(name) {
    return (name || 'relief').replace(/\.[^.]*$/, '');
}

document.getElementById('export-btn').addEventListener('click', () => {
    state.export = { state: 'running' };
    worker.postMessage({
        type: 'build', id: nextId++, purpose: 'export', params: { ...params },
        grid: params.max_grid,
    });
    render();
});

function finishExport(data) {
    if (data.type === 'error') {
        state.export = { state: 'error', error: data.message };
        return;
    }
    if (exportUrl) URL.revokeObjectURL(exportUrl);
    exportUrl = URL.createObjectURL(new Blob([data.stl], { type: 'model/stl' }));
    const file = `${stem(state.gpx.name)}.stl`;
    state.export = { state: 'done', file, faces: data.faces, watertight: data.watertight, seconds: data.seconds };

    const a = document.createElement('a');
    a.href = exportUrl;
    a.download = file;
    a.click();
}

// ---------- Status ----------
function setChip(id, cls, text) {
    const el = document.getElementById(`chip-${id}`);
    el.className = `chip ${cls || ''}`;
    el.lastElementChild.textContent = text;
}

function render() {
    for (const kind of ['gpx', 'dem']) {
        const K = kind.toUpperCase();
        const s = state[kind];
        const nameEl = document.getElementById(`${kind}-name`);
        nameEl.textContent = s.name || `No ${K} file selected`;
        nameEl.title = s.name ? `${s.name}${s.message ? ` (${s.message})` : ''}` : '';
        nameEl.classList.toggle('loaded', s.status === 'ok');
        if (s.status === 'loading') setChip(kind, 'busy', `${K} reading…`);
        else if (s.status === 'error') setChip(kind, 'error', `${K}: ${s.message}`);
        else if (s.status === 'ok') setChip(kind, 'ok', `${K} loaded`);
        else setChip(kind, '', K);
    }

    const p = state.preview;
    const busy = p.busy || p.pending;
    document.getElementById('view-busy').classList.toggle('show', busy && p.hasMesh);

    if (state.workerError) setChip('preview', 'error', state.workerError);
    else if (busy) setChip('preview', 'busy', p.hasMesh ? 'Updating preview…' : 'Building preview…');
    else if (p.error) setChip('preview', 'error', `Error: ${p.error}`);
    else if (p.hasMesh) setChip('preview', 'ok', `Preview ready (${p.info.seconds}s)`);
    else setChip('preview', '', ready() ? 'Ready' : 'Waiting for files');

    if (!p.hasMesh && (state.workerError || p.error || busy)) {
        overlay.hidden = false;
        const error = state.workerError || (!busy && p.error && `Preview failed: ${p.error}`);
        overlay.classList.toggle('error', !!error);
        overlay.textContent = error || 'Building preview…';
    } else {
        overlay.hidden = p.hasMesh;
        if (!p.hasMesh && overlay.innerHTML !== overlayHtml) {
            overlay.classList.remove('error');
            overlay.innerHTML = overlayHtml;
        }
    }

    const info = document.getElementById('view-info');
    if (p.info) {
        info.hidden = false;
        const [w, h] = p.info.dimensions;
        info.textContent = `${w.toFixed(0)} × ${h.toFixed(0)} mm · ${p.info.faces.toLocaleString()} faces · preview grid ${p.info.grid}`
            + (p.info.pieces > 1 ? ` · ⚠ terrain in ${p.info.pieces} separate pieces${p.info.pillars ? ', held up by the pillars' : ''}` : '')
            + (p.error && !busy ? ' · showing last valid preview' : '');
    }

    detailBox.hidden = !detailWanted();
    if (detailMarker) detailMarker.visible = !detailBox.hidden;
    const d = state.detail;
    detailCaption.textContent = d.busy || d.pending ? 'Building detail…'
        : d.error ? `Detail failed: ${d.error}`
        : d.info ? `${DETAIL_MM} mm at export grid ${d.info.grid} (${d.info.seconds}s) · double-click the model to move it` : '';
    document.getElementById('toggle-detail').disabled = !p.hasMesh;
    document.getElementById('reset-view').disabled = !p.hasMesh;
    document.getElementById('toggle-wireframe').disabled = !p.hasMesh;

    const exp = state.export;
    document.getElementById('export-btn').disabled = !ready() || exp.state === 'running';
    const result = document.getElementById('export-result');
    result.replaceChildren();
    if (exp.state === 'running') {
        result.innerHTML = `<span class="spinner" style="display:inline-block;vertical-align:middle"></span> Building STL…`;
    } else if (exp.state === 'done') {
        const a = document.createElement('a');
        a.href = exportUrl;
        a.download = exp.file;
        a.textContent = `📥 ${exp.file}`;
        result.append(a, ` · ${exp.faces.toLocaleString()} faces · ${exp.watertight ? 'watertight' : 'NOT watertight'} · ${exp.seconds}s`);
    } else if (exp.state === 'error') {
        const span = document.createElement('span');
        span.className = 'error';
        span.textContent = `Export failed: ${exp.error}`;
        result.append(span);
    }
}

buildParams();
showAllParams();
render();
