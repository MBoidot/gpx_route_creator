# GPX Route Creator - Web Interface

## Quick Start

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Run the server
```bash
python server.py
```

### 3. Open in browser
Navigate to: http://localhost:8000

## Features

- **Interactive 3D Visualization**: View your GPX route as a 3D relief model
- **Real-time Updates**: Adjust parameters with sliders and see changes instantly
- **File Upload**: Drag & drop GPX and DEM files
- **Export Options**: Choose between low-res (fast) and high-res (quality) STL export

## Usage

1. Upload your GPX file (route track)
2. Upload your DEM file (GeoTIFF elevation data)
3. Adjust parameters using the sliders:
   - Max Dimension: Maximum model size in mm
   - Margin: Area around the track in km
   - Base Thickness: Base of the model in mm
   - Relief: Vertical relief height in mm
   - Vertical Exaggeration: Scale factor for elevation
   - Sea Level: Elevation to flatten to (meters)
   - Route Width/Height: Dimensions of the raised route
   - Grid Resolution: Detail level of the mesh
4. View the 3D model in the canvas
5. Export as STL file

## Technical Details

- **Frontend**: HTML5, CSS3, JavaScript, Three.js
- **Backend**: Python HTTP server
- **3D Rendering**: Three.js for WebGL-based visualization
- **File Processing**: Background processing for mesh generation

## Notes

- The 3D model displayed in the browser is decimated for performance
- The exported STL file uses full resolution for quality
- Both files must be uploaded before processing begins
- DEM must cover the GPX track area with the specified margin
