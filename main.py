#!/usr/bin/env python3
"""
GPX to 3D Relief STL Converter - Main Entry Point
- Launches web interface for interactive 3D visualization
- Run this script to start the application
"""

import os
import sys
import webbrowser
from pathlib import Path

# Add parent directory to path so web.server can import from parent
sys.path.insert(0, str(Path(__file__).parent))

# Import and run the web server
from web.server import run_server

if __name__ == "__main__":
    print("=" * 60)
    print("GPX Route Creator - 3D Relief Generator")
    print("=" * 60)
    print("\nStarting web server...")
    print("Opening browser automatically...")
    
    # Start server in a way that allows browser to open
    # Use a separate thread to open the browser after server starts
    import threading
    import time
    
    def open_browser():
        time.sleep(1)  # Wait for server to start
        webbrowser.open('http://localhost:8000')
    
    # Start browser in background thread
    threading.Thread(target=open_browser, daemon=True).start()
    
    # Run the server
    try:
        run_server(port=8000)
    except KeyboardInterrupt:
        print("\nServer stopped")
