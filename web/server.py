#!/usr/bin/env python3
"""
Web Server for GPX to 3D Relief STL Converter
- Local web server with interactive GUI
- Low-resolution 3D preview rebuilt in the background on every parameter change
- Full-resolution STL export on demand
"""

import os
import sys
import json
import threading
import traceback
from functools import partial
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote

WEB_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WEB_DIR.parent
sys.path.insert(0, str(PROJECT_ROOT))

from parameter import (
    MAX_DIMENSION_MM,
    BASE_MM,
    MARGIN_KM,
    RELIEF_MM,
    VERTICAL_EXAGGERATION,
    SEA_LEVEL_M,
    ROUTE_WIDTH_MM,
    ROUTE_HEIGHT_MM,
    ROUTE_SAMPLE_STEP_M,
    ROUTE_PROFILE,
    ROUTE_MODE,
    MODEL_SHAPE,
    SHELL_MODE,
    SHELL_MM,
    PILLAR_DIAMETER_MM,
    PILLAR_SPACING_MM,
    ROUTE_SMOOTH_M,
    FRAME_WIDTH_MM,
    FRAME_HEIGHT_MM,
    MAX_GRID,
    PREVIEW_MAX_GRID,
    OUTPUT_DIR,
)
from modules.mesh_builder import ROUTE_PROFILES, MODEL_SHAPES, SHELL_MODES, ROUTE_MODES

UPLOAD_DIR = WEB_DIR / 'uploads'
EXPORT_DIR = PROJECT_ROOT / OUTPUT_DIR

CHOICE_PARAMS = {'route_profile': ROUTE_PROFILES, 'model_shape': MODEL_SHAPES,
                 'shell_mode': SHELL_MODES, 'route_mode': ROUTE_MODES}


class AppState:
    def __init__(self):
        self.lock = threading.Lock()
        self.gpx_path = None
        self.dem_path = None
        self.params = {
            'model_shape': MODEL_SHAPE,
            'max_dimension_mm': MAX_DIMENSION_MM,
            'base_mm': BASE_MM,
            'margin_km': MARGIN_KM,
            'relief_mm': RELIEF_MM,
            'vertical_exaggeration': VERTICAL_EXAGGERATION,
            'sea_level_m': SEA_LEVEL_M,
            'route_width_mm': ROUTE_WIDTH_MM,
            'route_height_mm': ROUTE_HEIGHT_MM,
            'route_sample_step_m': ROUTE_SAMPLE_STEP_M,
            'route_profile': ROUTE_PROFILE,
            'route_mode': ROUTE_MODE,
            'shell_mode': SHELL_MODE,
            'shell_mm': SHELL_MM,
            'pillar_diameter_mm': PILLAR_DIAMETER_MM,
            'pillar_spacing_mm': PILLAR_SPACING_MM,
            'route_smooth_m': ROUTE_SMOOTH_M,
            'frame_width_mm': FRAME_WIDTH_MM,
            'frame_height_mm': FRAME_HEIGHT_MM,
            'max_grid': MAX_GRID,
        }
        self.preview_pending = False
        self.preview_running = False
        self.preview_json = None
        self.preview_info = None
        self.mesh_version = 0
        self.last_error = None
        self.export = {'state': 'idle'}


app_state = AppState()
_reprojected_dems = {}


def _metric_dem(dem_path, lonlat):
    """Return (path, crs) of a DEM in a metric CRS, reprojecting geographic DEMs once per file."""
    import rasterio
    from pyproj import CRS
    from modules.geometry import local_metric_crs
    from modules.topography import reproject_dem_to_crs

    with rasterio.open(dem_path) as src:
        dem_crs = src.crs
    if not CRS(dem_crs).is_geographic:
        return dem_path, dem_crs

    target_crs = local_metric_crs(lonlat[:, 0], lonlat[:, 1])
    key = (str(dem_path), os.path.getmtime(dem_path), target_crs.to_string())
    if key not in _reprojected_dems:
        out = reproject_dem_to_crs(dem_path, target_crs)
        if out is None:
            raise ValueError("Failed to reproject DEM")
        _reprojected_dems[key] = out
    return _reprojected_dems[key], target_crs


FRAME_OVERLAP_MM = 0.5  # frame reaches this far over the terrain edge so the slicer can merge them


def build_model(gpx_path, dem_path, params, max_grid):
    """
    Build the model bodies.
    Returns (terrain, route_or_None, frame_or_None, pillars_or_None, width_mm, height_mm, terrain_pieces).

    The terrain fills the area inside the frame; 'max_dimension_mm' is the outer size
    (diameter for the round shape).
    """
    import numpy as np
    import rasterio
    from scipy.interpolate import RegularGridInterpolator

    from modules.gpx_importer import load_gpx, project_track, resample_line, smooth_line
    from modules.geometry import compute_bounds, compute_grid_dimensions
    from modules.topography import read_dem_reprojected
    from modules.mesh_builder import (
        make_terrain_mesh, make_shell_mesh, offset_below, cut_route, disc_grid,
        build_route_mesh, make_frame_mesh, rect_loop, circle_loop, MIN_FLOOR_MM,
        near_polyline, pillar_positions, make_pillars_mesh,
    )

    lonlat = load_gpx(gpx_path)

    # Areas the DEM does not cover (nodata or outside its extent) get altitude 0
    dem_path, target_crs = _metric_dem(dem_path, lonlat)
    with rasterio.open(dem_path) as src:
        dem_m = src.bounds

    xy = project_track(lonlat, target_crs)
    max_dim = params['max_dimension_mm']
    fw = params['frame_width_mm']
    round_shape = params['model_shape'] == 'round'

    if round_shape:
        width_mm = height_mm = max_dim
        center = (xy.min(axis=0) + xy.max(axis=0)) / 2
        radius_m = float(np.max(np.linalg.norm(xy - center, axis=1))) + params['margin_km'] * 1000
        bounds = (center[0] - radius_m, center[1] - radius_m, center[0] + radius_m, center[1] + radius_m)
    else:
        dem_aspect = (dem_m.right - dem_m.left) / (dem_m.top - dem_m.bottom)
        if dem_aspect >= 1:
            width_mm, height_mm = max_dim, max_dim / dem_aspect
        else:
            width_mm, height_mm = max_dim * dem_aspect, max_dim

    inner_w, inner_h = width_mm - 2 * fw, height_mm - 2 * fw
    if min(inner_w, inner_h) < 10:
        raise ValueError("Frame is too wide for the model size")
    if not round_shape:
        bounds = compute_bounds(xy, params['margin_km'], inner_w / inner_h)

    cols, rows = compute_grid_dimensions(bounds, inner_w, inner_h, int(max_grid))
    dem, _, _ = read_dem_reprojected(dem_path, target_crs, bounds, cols, rows)

    sea_mask = dem <= params['sea_level_m']
    land = dem[~sea_mask]
    if land.size == 0:
        raise ValueError("No land elevations found")

    zmin = min(float(np.nanmin(land)), params['sea_level_m'])
    zmax = float(np.nanpercentile(land, 99.7))
    if zmax <= zmin:
        zmax = zmin + 1.0

    relief_max = params['relief_mm'] * params['vertical_exaggeration']
    z = np.clip((dem - zmin) * relief_max / (zmax - zmin), 0, relief_max)
    z[sea_mask] = 0
    z += params['base_mm']

    # DEM rows run north->south; mesh y grows northward
    z = z[::-1, :]

    # Terrain occupies the inner area [fw, size - fw]
    x_mm = np.linspace(fw, fw + inner_w, cols)
    y_mm = np.linspace(fw, fw + inner_h, rows)
    dx, dy = x_mm[1] - x_mm[0], y_mm[1] - y_mm[0]
    mm_per_m = inner_w / (bounds[2] - bounds[0])

    route_xy_mm = resample_line(
        (smooth_line(xy, params['route_smooth_m']) - [bounds[0], bounds[1]]) * mm_per_m + fw,
        params['route_sample_step_m'] * mm_per_m
    )
    has_route = len(route_xy_mm) >= 2 and params['route_width_mm'] > 0 and params['route_height_mm'] > 0
    cut = params['route_mode'] == 'cut'
    hollow = params['shell_mode'] == 'hollow'
    shell = params['shell_mm']

    if hollow:
        if min(inner_w, inner_h) < 2 * shell + 5:
            raise ValueError("Shell is too thick for the model size")
        z_in = np.maximum(offset_below(z, dx, dy, shell), MIN_FLOOR_MM)

    def surface(xx, yy, grid):
        zz = RegularGridInterpolator((y_mm, x_mm), grid)(np.column_stack([yy.ravel(), xx.ravel()]))
        return xx, yy, zz.reshape(xx.shape)

    if round_shape:
        c, r_mm = max_dim / 2, inner_w / 2
        outer = surface(*disc_grid(cols, r_mm, c, c), z)
        inner = surface(*disc_grid(cols, r_mm - shell, c, c), z_in) if hollow else None
    else:
        outer = (*np.meshgrid(x_mm, y_mm), z)
        inner = surface(*np.meshgrid(np.linspace(fw + shell, fw + inner_w - shell, cols),
                                     np.linspace(fw + shell, fw + inner_h - shell, rows)), z_in) if hollow else None
    terrain = make_shell_mesh(outer, inner) if hollow else make_terrain_mesh(*outer)
    terrain.remove_unreferenced_vertices()

    # Slot through the whole terrain along the track: light shines straight through.
    # A track that loops encloses islands, which come out as separate pieces.
    pieces = 1
    if cut and has_route:
        terrain = cut_route(terrain, route_xy_mm, params['route_width_mm'])
        pieces = terrain.body_count

    # Pillars under a hollow terrain, so it (and every island the cut leaves) stands on a
    # flat surface. They avoid the slot and the walls, and reach into the shell.
    pillars = None
    pd = params['pillar_diameter_mm']
    if hollow and pd > 0:
        xx, yy = np.meshgrid(x_mm, y_mm)
        inset = shell + pd / 2
        if round_shape:
            allowed = np.hypot(xx - max_dim / 2, yy - max_dim / 2) <= inner_w / 2 - inset
        else:
            allowed = ((xx >= fw + inset) & (xx <= fw + inner_w - inset)
                       & (yy >= fw + inset) & (yy <= fw + inner_h - inset))
        if cut and has_route:
            allowed &= ~near_polyline(route_xy_mm, xx, yy, params['route_width_mm'] / 2 + pd / 2 + 0.3)
        z_at = RegularGridInterpolator((y_mm, x_mm), z, bounds_error=False, fill_value=None)
        ring = np.column_stack([np.cos(np.arange(8) * np.pi / 4), np.sin(np.arange(8) * np.pi / 4)]) * pd / 2

        def pillar_top(x, y):
            # Inside the shell over the whole footprint: below the lowest surface point by half the shell
            pts = np.vstack([[x, y], ring + [x, y]])
            return float(z_at(pts[:, ::-1]).min()) - shell / 2

        pillars = make_pillars_mesh(pillar_positions(allowed, x_mm, y_mm, params['pillar_spacing_mm']),
                                    pd / 2, pillar_top)

    route = None
    if has_route and not cut:
        route = build_route_mesh(route_xy_mm, z, x_mm, y_mm,
                                 params['route_width_mm'], params['route_height_mm'],
                                 params['route_profile'])

    frame = None
    if fw > 0:
        overlap = min(FRAME_OVERLAP_MM, fw / 2)
        z_top = params['base_mm'] + params['frame_height_mm']
        if round_shape:
            c = max_dim / 2
            frame = make_frame_mesh(circle_loop(c, c, c), circle_loop(c, c, c - fw - overlap), z_top)
        else:
            frame = make_frame_mesh(rect_loop(0, 0, width_mm, height_mm),
                                    rect_loop(fw + overlap, fw + overlap,
                                              width_mm - fw - overlap, height_mm - fw - overlap),
                                    z_top)

    return terrain, route, frame, pillars, width_mm, height_mm, pieces


def _mesh_arrays(mesh):
    import numpy as np
    return {
        'vertices': np.round(mesh.vertices, 3).ravel().tolist(),
        'faces': mesh.faces.ravel().tolist(),
    }


def preview_grid(params):
    """The main 3D view uses the export grid, capped so it stays quick to rebuild."""
    return min(int(params['max_grid']), PREVIEW_MAX_GRID)


def request_preview():
    """Schedule a preview rebuild; rapid calls are coalesced into one rebuild with the latest params."""
    with app_state.lock:
        if not (app_state.gpx_path and app_state.dem_path):
            return
        app_state.preview_pending = True
        if app_state.preview_running:
            return
        app_state.preview_running = True
    threading.Thread(target=_preview_worker, daemon=True).start()


def _preview_worker():
    import time
    while True:
        with app_state.lock:
            if not app_state.preview_pending:
                app_state.preview_running = False
                return
            app_state.preview_pending = False
            gpx, dem, params = app_state.gpx_path, app_state.dem_path, dict(app_state.params)

        t0 = time.perf_counter()
        try:
            terrain, route, frame, pillars, width_mm, height_mm, pieces = build_model(
                gpx, dem, params, preview_grid(params))
            info = {
                'dimensions': [width_mm, height_mm],
                'pieces': pieces,
                'faces': sum(len(m.faces) for m in (terrain, route, frame, pillars) if m is not None),
                'seconds': round(time.perf_counter() - t0, 2),
            }
            payload = json.dumps({
                'terrain': _mesh_arrays(terrain),
                'route': _mesh_arrays(route) if route is not None else None,
                'frame': _mesh_arrays(frame) if frame is not None else None,
                'pillars': _mesh_arrays(pillars) if pillars is not None else None,
                **info,
            }).encode()
            with app_state.lock:
                app_state.mesh_version += 1
                app_state.preview_json = payload
                app_state.preview_info = info
                app_state.last_error = None
            print(f"Preview #{app_state.mesh_version}: {info['faces']} faces in {info['seconds']}s")
        except Exception as e:
            traceback.print_exc()
            with app_state.lock:
                app_state.last_error = str(e)


def start_export(resolution):
    with app_state.lock:
        if app_state.export['state'] == 'running':
            return False
        app_state.export = {'state': 'running', 'resolution': resolution}
        gpx, dem, params = app_state.gpx_path, app_state.dem_path, dict(app_state.params)

    def worker():
        import trimesh
        from modules.exporter import export_stl, check_watertight
        try:
            grid = preview_grid(params) if resolution == 'low' else params['max_grid']
            bodies = build_model(gpx, dem, params, grid)[:4]
            mesh = trimesh.util.concatenate([b for b in bodies if b is not None])
            suffix = '_low' if resolution == 'low' else ''
            out = EXPORT_DIR / f"{Path(gpx).stem}{suffix}.stl"
            EXPORT_DIR.mkdir(parents=True, exist_ok=True)
            export_stl(mesh, str(out))
            watertight, volume = check_watertight(mesh)
            result = {
                'state': 'done', 'resolution': resolution, 'file': out.name,
                'faces': len(mesh.faces), 'watertight': bool(watertight),
            }
        except Exception as e:
            traceback.print_exc()
            result = {'state': 'error', 'resolution': resolution, 'error': str(e)}
        with app_state.lock:
            app_state.export = result

    threading.Thread(target=worker, daemon=True).start()
    return True


class RequestHandler(SimpleHTTPRequestHandler):
    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        # Status is polled several times per second; keep the console readable
        if '/api/status' not in self.path:
            super().log_message(fmt, *args)

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)

        if url.path == '/api/status':
            with app_state.lock:
                self._json({
                    'processing': app_state.preview_running,
                    'mesh_version': app_state.mesh_version,
                    'preview': app_state.preview_info,
                    'error': app_state.last_error,
                    'gpx': Path(app_state.gpx_path).name if app_state.gpx_path else None,
                    'dem': Path(app_state.dem_path).name if app_state.dem_path else None,
                    'params': app_state.params,
                    'export': app_state.export,
                })
            return

        if url.path == '/api/mesh':
            with app_state.lock:
                payload, version = app_state.preview_json, app_state.mesh_version
            if payload is None:
                self._json({'version': 0})
                return
            body = b'{"version": %d, ' % version + payload[1:]
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return

        if url.path == '/api/update_params':
            changed = set()
            with app_state.lock:
                old_grid = preview_grid(app_state.params)
                for key, value in query.items():
                    if key not in app_state.params:
                        continue
                    try:
                        if key in CHOICE_PARAMS:
                            if value[0] not in CHOICE_PARAMS[key]:
                                continue
                            app_state.params[key] = value[0]
                        elif key == 'max_grid':
                            app_state.params[key] = int(float(value[0]))
                        else:
                            app_state.params[key] = float(value[0])
                        changed.add(key)
                    except ValueError:
                        pass
                params = dict(app_state.params)
            # Above PREVIEW_MAX_GRID the export grid no longer changes the main view
            if changed - {'max_grid'} or preview_grid(params) != old_grid:
                request_preview()
            self._json({'status': 'ok', 'params': params})
            return

        if url.path == '/api/process':
            if not (app_state.gpx_path and app_state.dem_path):
                self._json({'status': 'error', 'error': 'No files uploaded'}, 400)
                return
            request_preview()
            self._json({'status': 'ok'})
            return

        if url.path == '/api/export':
            if not (app_state.gpx_path and app_state.dem_path):
                self._json({'status': 'error', 'error': 'No files uploaded'}, 400)
                return
            resolution = query.get('resolution', ['high'])[0]
            if resolution not in ('low', 'high'):
                resolution = 'high'
            started = start_export(resolution)
            self._json({'status': 'ok' if started else 'busy'}, 202 if started else 409)
            return

        if url.path == '/api/download':
            name = Path(query.get('file', [''])[0]).name
            path = EXPORT_DIR / name
            if not name.lower().endswith('.stl') or not path.is_file():
                self._json({'status': 'error', 'error': 'File not found'}, 404)
                return
            data = path.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'model/stl')
            self.send_header('Content-Length', str(len(data)))
            ascii_name = name.encode('ascii', 'replace').decode().replace('?', '_')
            self.send_header('Content-Disposition',
                             f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(name)}')
            self.end_headers()
            self.wfile.write(data)
            return

        if url.path == '/':
            self.path = '/index.html'
        return super().do_GET()

    def end_headers(self):
        if not self.path.startswith('/api/'):
            self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def do_POST(self):
        if not self.path.startswith('/api/upload'):
            self._json({'status': 'error', 'error': 'Not found'}, 404)
            return

        import cgi
        form = cgi.FieldStorage(fp=self.rfile, headers=self.headers, environ={'REQUEST_METHOD': 'POST'})
        kind = 'gpx' if 'gpx' in form else 'dem' if 'dem' in form else None
        if kind is None:
            self._json({'status': 'error', 'error': 'Expected a gpx or dem file field'}, 400)
            return

        item = form[kind]
        UPLOAD_DIR.mkdir(exist_ok=True)
        dest = UPLOAD_DIR / os.path.basename(item.filename)
        dest.write_bytes(item.value)
        with app_state.lock:
            setattr(app_state, f'{kind}_path', str(dest))
        self._json({'status': 'ok', 'file': dest.name})
        request_preview()


class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server silently share a port already in use
    allow_reuse_address = sys.platform != 'win32'
    daemon_threads = True


def _bind(handler, port, attempts=10):
    for p in range(port, port + attempts):
        try:
            return Server(("127.0.0.1", p), handler)
        except OSError as e:
            print(f"Port {p} unavailable ({e.strerror or e}), trying {p + 1}...")
    raise OSError(f"No free port between {port} and {port + attempts - 1}")


def run_server(port=8000, open_browser=False):
    UPLOAD_DIR.mkdir(exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    handler = partial(RequestHandler, directory=str(WEB_DIR))
    with _bind(handler, port) as httpd:
        url = f"http://127.0.0.1:{httpd.server_address[1]}"
        print(f"Serving at {url}")
        print("Press Ctrl+C to stop")
        if open_browser:
            import webbrowser
            threading.Timer(0.5, webbrowser.open, [url]).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped")


if __name__ == "__main__":
    run_server()
