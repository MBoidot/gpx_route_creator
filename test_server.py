#!/usr/bin/env python3
import sys
import time
import threading
from web.server import run_server

def run():
    run_server(port=8001)

# Start server in thread
t = threading.Thread(target=run, daemon=True)
t.start()

# Wait for server to start
time.sleep(2)
print("Server should be running on http://localhost:8001")

# Try to access it
import urllib.request
try:
    response = urllib.request.urlopen('http://localhost:8001')
    print(f"Server responded with status: {response.status}")
except Exception as e:
    print(f"Error accessing server: {e}")

# Keep running for a bit
time.sleep(5)
