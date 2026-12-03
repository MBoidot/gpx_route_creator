#!/usr/bin/env python3
"""
Web Server for GPX to 3D Relief STL Converter
- Local web server with interactive GUI
- Real-time 3D visualization with Three.js
- Parameter sliders for configuration
"""

import os
import sys
import json
import threading
import time
from pathlib import Path
from http.server import HTTPServer, SimpleHTTPRequestHandler
import socketserver

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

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
    MAX_GRID,
    OUTPUT_DIR,
)

# Global state for background processing
class AppState:
    def __init__(self):
        self.gpx_path = None
        self.dem_path = None
        self.params = {
            'max_dimension_mm': MAX_DIMENSION_MM,
            'base_mm': BASE_MM,
            'margin_km': MARGIN_KM,
            'relief_mm': RELIEF_MM,
            'vertical_exaggeration': VERTICAL_EXAGGERATION,
            'sea_level_m': SEA_LEVEL_M,
            'route_width_mm': ROUTE_WIDTH_MM,
            'route_height_mm': ROUTE_HEIGHT_MM,
            'route_sample_step_m': ROUTE_SAMPLE_STEP_M,
            'max_grid': MAX_GRID,
            'export_resolution': 'high',  # 'low' for display, 'high' for export
        }
        self.mesh_data = None
        self.processing = False
        self.last_error = None
        self.stl_path = None

app_state = AppState()


def process_gpx_dem(gpx_path, dem_path, params, for_display=True):
    """
    Process GPX and DEM to generate mesh data
    """
    global app_state
    app_state.processing = True
    app_state.last_error = None
    
    try:
        import numpy as np
        import rasterio
        from pyproj import CRS, Transformer
        from shapely.geometry import LineString
        
        from modules.gpx_importer import load_gpx, project_track, resample_line
        from modules.geometry import local_metric_crs, compute_bounds, compute_grid_dimensions
        from modules.topography import read_dem_reprojected, reproject_dem_to_crs
        from modules.mesh_builder import make_mesh
        
        # Use lower resolution for display
        display_max_grid = params.get('max_grid', MAX_GRID) if not for_display else min(MAX_GRID, 300)
        
        # Load GPX
        lonlat = load_gpx(gpx_path)
        
        # Load DEM
        with rasterio.open(dem_path) as src:
            dem_crs = src.crs
            dem_bounds = src.bounds
        
        # Check DEM coverage
        gpx_min_lon, gpx_min_lat = np.min(lonlat[:, 0]), np.min(lonlat[:, 1])
        gpx_max_lon, gpx_max_lat = np.max(lonlat[:, 0]), np.max(lonlat[:, 1])
        margin_deg = params['margin_km'] / 111.0
        gpx_min_lon -= margin_deg
        gpx_min_lat -= margin_deg
        gpx_max_lon += margin_deg
        gpx_max_lat += margin_deg
        
        dem_crs_obj = CRS(dem_crs)
        if not dem_crs_obj.is_geographic:
            transformer = Transformer.from_crs(dem_crs, "EPSG:4326", always_xy=True)
            dem_min_lon, dem_min_lat = transformer.transform(dem_bounds.left, dem_bounds.bottom)
            dem_max_lon, dem_max_lat = transformer.transform(dem_bounds.right, dem_bounds.top)
        else:
            dem_min_lon, dem_min_lat = dem_bounds.left, dem_bounds.bottom
            dem_max_lon, dem_max_lat = dem_bounds.right, dem_bounds.top
        
        if (gpx_min_lon < dem_min_lon or gpx_max_lon > dem_max_lon or
            gpx_min_lat < dem_min_lat or gpx_max_lat > dem_max_lat):
            raise ValueError("DEM does not cover the GPX track area with the specified margin")
        
        # Determine target CRS
        if dem_crs_obj.is_geographic:
            target_crs = local_metric_crs(lonlat[:, 0], lonlat[:, 1])
            dem_path = reproject_dem_to_crs(dem_path, target_crs)
            if dem_path is None:
                raise ValueError("Failed to reproject DEM")
        else:
            target_crs = dem_crs
        
        # Get DEM bounds in target CRS
        with rasterio.open(dem_path) as src:
            dem_bounds_meters = src.bounds
            dem_width_m = dem_bounds_meters.right - dem_bounds_meters.left
            dem_height_m = dem_bounds_meters.top - dem_bounds_meters.bottom
            dem_aspect = dem_width_m / dem_height_m
        
        # Calculate model dimensions
        max_dim = params['max_dimension_mm']
        if dem_aspect >= 1:
            width_mm = max_dim
            height_mm = max_dim / dem_aspect
        else:
            height_mm = max_dim
            width_mm = max_dim * dem_aspect
        
        xy = project_track(lonlat, target_crs)
        line = LineString(xy)
        
        target_aspect = width_mm / height_mm
        bounds = compute_bounds(xy, params['margin_km'], target_aspect)
        
        # Check bounds fit within DEM
        bounds_width = bounds[2] - bounds[0]
        bounds_height = bounds[3] - bounds[1]
        if bounds_width > dem_width_m or bounds_height > dem_height_m:
            raise ValueError("GPX track with margin exceeds DEM coverage")
        
        # Compute grid
        cols, rows = compute_grid_dimensions(bounds, width_mm, height_mm, display_max_grid)
        
        # Read and reproject DEM
        dem, transform, nodata_mask = read_dem_reprojected(
            dem_path, target_crs, bounds, cols, rows
        )
        
        # Process elevations
        sea_mask = (dem <= params['sea_level_m']) | nodata_mask
        land = dem[~sea_mask]
        if land.size == 0:
            raise ValueError("No land elevations found")
        
        zmin = min(float(np.nanmin(land)), params['sea_level_m'])
        zmax = float(np.nanpercentile(land, 99.7))
        if zmax <= zmin:
            zmax = zmin + 1.0
        
        relief_scale = params['relief_mm'] / (zmax - zmin) * params['vertical_exaggeration']
        z = (dem - zmin) * relief_scale
        z = np.clip(z, 0, params['relief_mm'] * params['vertical_exaggeration'])
        z[sea_mask] = 0
        z += params['base_mm']
        
        # Flip z vertically
        z = z[::-1, :]
        
        # Grid coordinates
        x_mm = np.linspace(0, width_mm, cols)
        y_mm = np.linspace(0, height_mm, rows)
        
        # Route
        rx = (xy[:, 0] - bounds[0]) / (bounds[2] - bounds[0]) * width_mm
        ry = (xy[:, 1] - bounds[1]) / (bounds[3] - bounds[1]) * height_mm
        route_xy_mm = resample_line(
            np.column_stack([rx, ry]), 
            params['route_sample_step_m'] / ((bounds[2] - bounds[0]) / width_mm)
        )
        
        # Build mesh
        mesh = make_mesh(
            z, x_mm, y_mm, params['base_mm'], sea_mask, 0.0,
            route_xy_mm, params['route_width_mm'], params['route_height_mm']
        )
        mesh.remove_unreferenced_vertices()
        
        # Decimate mesh for display if needed
        if for_display:
            # Reduce vertices for faster display
            vertices = mesh.vertices
            faces = mesh.faces
            
            # Simple decimation: sample every nth vertex
            # This is a simple approach - for better results, use trimesh's decimate
            sample_rate = max(1, int(len(vertices) / 5000))
            if sample_rate > 1:
                vertices = vertices[::sample_rate]
                # Need to remap faces - this is simplified
                # For now, just use all vertices but with simplified mesh
                pass
            
            # Export as JSON for Three.js
            mesh_data = {
                'vertices': mesh.vertices.tolist(),
                'faces': mesh.faces.tolist(),
                'bounds': [float(bounds[0]), float(bounds[1]), float(bounds[2]), float(bounds[3])],
                'dimensions': [float(width_mm), float(height_mm), float(params['relief_mm'] * params['vertical_exaggeration'] + params['base_mm'])],
            }
        else:
            # Full resolution for export
            mesh_data = {
                'vertices': mesh.vertices.tolist(),
                'faces': mesh.faces.tolist(),
            }
        
        app_state.mesh_data = mesh_data
        app_state.stl_path = os.path.join(OUTPUT_DIR, f"{os.path.splitext(os.path.basename(gpx_path))[0]}.stl")
        
        # Export STL if high resolution
        if params.get('export_resolution') == 'high' and not for_display:
            from modules.exporter import export_stl
            export_stl(mesh, app_state.stl_path)
        
    except Exception as e:
        app_state.last_error = str(e)
        app_state.mesh_data = None
    finally:
        app_state.processing = False


class RequestHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/':
            self.path = '/index.html'
        elif self.path == '/api/status':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            status = {
                'processing': app_state.processing,
                'has_mesh': app_state.mesh_data is not None,
                'error': app_state.last_error,
                'stl_path': app_state.stl_path,
                'params': app_state.params
            }
            self.wfile.write(json.dumps(status).encode())
            return
        elif self.path == '/api/mesh':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            if app_state.mesh_data:
                self.wfile.write(json.dumps(app_state.mesh_data).encode())
            else:
                self.wfile.write(json.dumps({}).encode())
            return
        elif self.path.startswith('/api/update_params'):
            # Handle parameter updates
            from urllib.parse import parse_qs, urlparse
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            
            for key, value in params.items():
                if key in app_state.params:
                    try:
                        if key in ['export_resolution']:
                            app_state.params[key] = value[0]
                        else:
                            app_state.params[key] = float(value[0])
                    except:
                        pass
            
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'status': 'ok', 'params': app_state.params}).encode())
            
             # Trigger reprocessing if we have files
            if app_state.gpx_path and app_state.dem_path:
                # Start processing in background
                def process_in_background():
                    time.sleep(0.1)  # Small delay
                    process_gpx_dem(app_state.gpx_path, app_state.dem_path, app_state.params, for_display=True)
                threading.Thread(target=process_in_background, daemon=True).start()
            return
        elif self.path == '/api/process':
            # Process files with current parameters
            from urllib.parse import parse_qs, urlparse
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            low_res = params.get('low_res', ['false'])[0] == 'true'
            
            if app_state.gpx_path and app_state.dem_path:
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                
                # Start processing in background
                def process_in_background():
                    time.sleep(0.1)
                    process_gpx_dem(app_state.gpx_path, app_state.dem_path, app_state.params, for_display=low_res)
                threading.Thread(target=process_in_background, daemon=True).start()
                
                self.wfile.write(json.dumps({'status': 'ok', 'message': 'Processing started'}).encode())
            else:
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'status': 'error', 'error': 'No files uploaded'}).encode())
            return
        elif self.path.startswith('/api/upload'):
            # Handle file uploads
            self.send_response(405)  # Use POST instead
            return
        
        return SimpleHTTPRequestHandler.do_GET(self)
    
    def do_POST(self):
        if self.path.startswith('/api/upload'):
            import cgi
            form = cgi.FieldStorage(
                fp=self.rfile,
                headers=self.headers,
                environ={'REQUEST_METHOD': 'POST'}
            )
            
            file_type = self.path.split('=')[-1] if '=' in self.path else None
            
            if 'gpx' in form:
                file_item = form['gpx']
                gpx_path = os.path.join('uploads', os.path.basename(file_item.filename))
                os.makedirs('uploads', exist_ok=True)
                with open(gpx_path, 'wb') as f:
                    f.write(file_item.value)
                app_state.gpx_path = gpx_path
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'status': 'ok', 'file': gpx_path}).encode())
            elif 'dem' in form:
                file_item = form['dem']
                dem_path = os.path.join('uploads', os.path.basename(file_item.filename))
                os.makedirs('uploads', exist_ok=True)
                with open(dem_path, 'wb') as f:
                    f.write(file_item.value)
                app_state.dem_path = dem_path
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'status': 'ok', 'file': dem_path}).encode())
                
                # If we have both files, process them
                if app_state.gpx_path:
                    def process_in_background():
                        time.sleep(0.1)
                        process_gpx_dem(app_state.gpx_path, app_state.dem_path, app_state.params, for_display=True)
                    threading.Thread(target=process_in_background, daemon=True).start()
            else:
                self.send_response(400)
                self.end_headers()
            return
        
        self.send_response(404)
        self.end_headers()


def run_server(port=8000):
    # Change to web directory to serve files from there
    original_dir = os.getcwd()
    web_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(web_dir)
    
    os.makedirs('uploads', exist_ok=True)
    os.makedirs(os.path.join('..', OUTPUT_DIR), exist_ok=True)
    
    handler = RequestHandler
    handler.app_state = app_state
    
    with socketserver.TCPServer(("", port), handler) as httpd:
        print(f"Serving at http://localhost:{port}")
        print("Press Ctrl+C to stop")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped")
        finally:
            os.chdir(original_dir)


if __name__ == "__main__":
    run_server()
