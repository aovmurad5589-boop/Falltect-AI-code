import cv2
import json
import time
import threading
import socket
import webbrowser
from queue import Queue, Empty
from flask import Flask, Response, render_template
from flask_sock import Sock
from flaredantic import FlareTunnel, FlareConfig

# Local Imports 
from new_detector import detect
from publicserver import send_alert, send_url

import os
import sys
import json

# This points to the folder where your .exe is sitting on the desktop/folder
if getattr(sys, 'frozen', False):
    # Running as a bundled EXE
    base_dir = os.path.dirname(sys.executable)
else:
    # Running as a normal Python script
    base_dir = os.path.dirname(os.path.abspath(__file__))

config_path = os.path.join(base_dir, "config.json")

try:
    with open(config_path, "r") as f:
        full_config = json.load(f)
except FileNotFoundError:
    print(f"Error: {config_path} not found next to the EXE!")
    exit()

# =====================================================
# Flask & Global State
# =====================================================
app = Flask(__name__)
sock = Sock(app)

# Structure: { cam_id: frame_numpy_array }
camera_streams = {}
stream_lock = threading.Lock()

clients_lock = threading.Lock()
client_queues = set()

# =====================================================
# Camera Processor Class
# =====================================================
class CameraProcessor:
    def __init__(self, cam_id, config, guild_ids):
        self.cam_id = cam_id
        self.config = config  # Contains 'source', 'height_cm', 'tilt_angle'
        self.guild_ids = guild_ids
        self.running = True
        
        # Fall Detection State per Camera
        self.first_fall_time = None
        self.alert_sent = False
        self.was_fallen_last_frame = False

    def run(self):
        print(f"[*] Starting Stream: {self.cam_id} Source: {self.config['source']}")
        cap = cv2.VideoCapture(self.config['source'])
        
        # Optimization: Standardize resolution for processing
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        
        frame_count = 0
        while self.running:
            ret, frame = cap.read()
            if not ret:
                time.sleep(2) # Wait and retry if stream drops
                cap.open(self.config['source'])
                continue

            frame_count += 1
            # Process every 2nd frame to save CPU
            if frame_count % 2 == 0:
                try:
                    # --- THE KEY CHANGE IS HERE ---
                    # We pass the individual camera's config (height/angle) to detect()
                    actually_fallen, info, annotated, _ = detect(frame, cam_config=self.config) 
                    
                    # Handle the alert timing logic
                    self.handle_fall_logic(actually_fallen, frame)
                    
                    # Update the global stream buffer for the Flask UI
                    with stream_lock:
                        camera_streams[self.cam_id] = annotated if annotated is not None else frame
                
                except Exception as e:
                    print(f"Error processing {self.cam_id}: {e}")

            time.sleep(0.01)
        cap.release()

    def handle_fall_logic(self, actually_fallen, frame):
        """Logic to ensure we don't spam alerts and only trigger on sustained falls."""
        if actually_fallen:
            now = time.time()
            if self.first_fall_time is None:
                self.first_fall_time = now
                self.alert_sent = False
            else:
                elapsed = now - self.first_fall_time
                # Alert triggers if person is down for more than 2.0 seconds
                if elapsed >= 2.0 and not self.alert_sent:
                    print(f"🚨 ALERT: Fall detected on {self.cam_id}")
                    for gid in self.guild_ids:
                        send_alert(frame, gid)
                    
                    # Notify Web UI via WebSocket
                    with clients_lock:
                        for q in client_queues:
                            q.put(f"FALL:{self.cam_id}")
                    self.alert_sent = True
        else:
            # Reset state if they stand back up
            self.first_fall_time = None
            self.alert_sent = False

# =====================================================
# Routes & Streaming
# =====================================================
@app.route("/")
def index():
    # Show all active camera IDs on the dashboard
    return render_template("index.html", cam_ids=list(camera_streams.keys()))

@app.route("/video_feed/<cam_id>")
def video_feed(cam_id):
    def gen():
        while True:
            with stream_lock:
                frame = camera_streams.get(cam_id)
            
            if frame is None:
                time.sleep(0.1)
                continue

            ret, buffer = cv2.imencode(".jpg", frame)
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + buffer.tobytes() + b'\r\n')
            time.sleep(0.05) 
    return Response(gen(), mimetype='multipart/x-mixed-replace; boundary=frame')

@sock.route('/ws')
def ws(ws):
    q = Queue()
    with clients_lock:
        client_queues.add(q)
    try:
        while True:
            msg = q.get()
            ws.send(msg)
    finally:
        with clients_lock:
            client_queues.remove(q)

# =====================================================
# Main Execution
# =====================================================
def start_tunnel(guild_ids):
    config = FlareConfig(port=5000)
    with FlareTunnel(config) as tunnel:
        public_url = tunnel.tunnel_url
        print(f"🔗 Public URL: {public_url}")
        for gid in guild_ids:
            send_url(public_url, gid)
        
        # Open local dashboard automatically
        webbrowser.open("http://127.0.0.1:5000")
        while True: time.sleep(1)

if __name__ == "__main__":
    # 1. Load the JSON config from setter.py
    try:
        with open("config.json", "r") as f:
            full_config = json.load(f)
    except FileNotFoundError:
        print("Error: config.json not found. Run your Setter App first!")
        exit()

    guild_ids = full_config.get("discord_guild_ids", [])
    
    # 2. Start independent threads for each camera
    for i, cam_conf in enumerate(full_config.get("cameras", [])):
        cam_id = f"Camera_{i+1}"
        # Initial empty frame
        camera_streams[cam_id] = None 
        
        proc = CameraProcessor(cam_id, cam_conf, guild_ids)
        t = threading.Thread(target=proc.run, daemon=True)
        t.start()

    # 3. Start Cloudflare Tunnel and Flask Server
    threading.Thread(target=start_tunnel, args=(guild_ids,), daemon=True).start()
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=False)