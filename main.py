#!/usr/bin/env python3
"""
GPX to 3D Relief STL Converter - Main Entry Point
- Launches web interface for interactive 3D visualization
- Run this script to start the application
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from web.server import run_server

if __name__ == "__main__":
    print("=" * 60)
    print("GPX Route Creator - 3D Relief Generator")
    print("=" * 60)
    print("\nStarting web server...")
    run_server(port=8000, open_browser=True)
