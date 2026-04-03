import os
import sys
import json
import cv2
import threading
from pathlib import Path
import winreg as reg

from kivy.app import App
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.gridlayout import GridLayout
from kivy.uix.spinner import Spinner
from kivy.core.window import Window
from kivy.metrics import dp

if getattr(sys, 'frozen', False):
    # Path of the folder where the .exe is located
    base_dir = os.path.dirname(sys.executable)
else:
    # Path of the folder where the .py script is located
    base_dir = os.path.dirname(os.path.abspath(__file__))

# Define the shared path
CONFIG_FILE = os.path.join(base_dir, "config.json")

Window.size = (700, 800)

def scan_usb_cameras():
    """Checks indices 0-5 to see which USB cameras are physically connected."""
    available_indices = []
    for i in range(5):
        cap = cv2.VideoCapture(i, cv2.CAP_DSHOW) # CAP_DSHOW is faster for scanning on Windows
        if cap.isOpened():
            available_indices.append(str(i))
            cap.release()
    return available_indices

class CameraRow(BoxLayout):
    def __init__(self, source="", height="200", angle="30", usb_list=[], **kwargs):
        super().__init__(orientation='horizontal', size_hint_y=None, height=dp(50), spacing=5, **kwargs)
        
        # Source Selection: Spinner for USB or TextInput for URL
        self.usb_options = ["Custom/URL"] + usb_list
        self.source_spinner = Spinner(
            text=str(source) if str(source) in self.usb_options else "Custom/URL",
            values=self.usb_options,
            size_hint_x=0.4
        )
        
        self.url_input = TextInput(
            text=str(source) if str(source) not in usb_list else "",
            hint_text="rtsp:// or http://",
            multiline=False,
            size_hint_x=0.6,
            readonly=(self.source_spinner.text != "Custom/URL")
        )
        
        # Logic to toggle URL input based on Spinner
        self.source_spinner.bind(text=self.on_spinner_change)

        self.height_input = TextInput(text=str(height), hint_text="H(cm)", multiline=False, size_hint_x=0.2)
        self.angle_input = TextInput(text=str(angle), hint_text="Deg(°)", multiline=False, size_hint_x=0.2)
        
        self.remove_btn = Button(text="X", size_hint_x=0.1, background_color=(0.8, 0.2, 0.2, 1))
        self.remove_btn.bind(on_press=self.remove_self)

        self.add_widget(self.source_spinner)
        self.add_widget(self.url_input)
        self.add_widget(self.height_input)
        self.add_widget(self.angle_input)
        self.add_widget(self.remove_btn)

    def on_spinner_change(self, spinner, text):
        if text == "Custom/URL":
            self.url_input.readonly = False
            self.url_input.background_color = (1, 1, 1, 1)
        else:
            self.url_input.readonly = True
            self.url_input.text = "" 
            self.url_input.background_color = (0.9, 0.9, 0.9, 1)

    def get_source(self):
        if self.source_spinner.text == "Custom/URL":
            return self.url_input.text.strip()
        return int(self.source_spinner.text)

    def remove_self(self, instance):
        self.parent.remove_widget(self)

class IDManager(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation='vertical', padding=15, spacing=10, **kwargs)
        self.detected_usb = []

        # --- HEADER & SCAN ---
        header = BoxLayout(size_hint_y=None, height=dp(50))
        header.add_widget(Label(text="Security Config Manager", font_size='20sp', bold=True))
        
        self.scan_btn = Button(text="🔍 Rescan USB", size_hint_x=0.3)
        self.scan_btn.bind(on_press=self.perform_scan)
        header.add_widget(self.scan_btn)
        self.add_widget(header)

        # --- DISCORD SECTION ---
        self.add_widget(Label(text="Discord Guild IDs (Comma Separated)", size_hint_y=None, height=dp(30)))
        self.guild_input = TextInput(hint_text="ID1, ID2...", size_hint_y=None, height=dp(40), multiline=False)
        self.add_widget(self.guild_input)

        # --- CAMERA LIST ---
        self.add_widget(Label(text="Cameras: [Select Source | or Paste URL | Height | Angle]", size_hint_y=None, height=dp(30)))
        self.scroll = ScrollView()
        self.cam_list = GridLayout(cols=1, spacing=5, size_hint_y=None)
        self.cam_list.bind(minimum_height=self.cam_list.setter('height'))
        self.scroll.add_widget(self.cam_list)
        self.add_widget(self.scroll)

        # --- FOOTER BUTTONS ---
        btn_layout = BoxLayout(size_hint_y=None, height=dp(60), spacing=10)
        self.add_btn = Button(text="➕ Add New Camera", background_color=(0, 0.5, 0.8, 1))
        self.add_btn.bind(on_press=lambda x: self.add_camera_row())
        
        self.save_btn = Button(text="💾 Save Configuration", background_color=(0.1, 0.7, 0.3, 1))
        self.save_btn.bind(on_press=self.save_config)
        
        btn_layout.add_widget(self.add_btn)
        btn_layout.add_widget(self.save_btn)
        self.add_widget(btn_layout)

        # Initial Scan and Load
        self.perform_scan()
        self.load_config()

    def perform_scan(self, instance=None):
        self.scan_btn.text = "Scanning..."
        self.detected_usb = scan_usb_cameras()
        self.scan_btn.text = f"🔍 Found {len(self.detected_usb)} USB"
        # Update existing spinners if needed
        for row in self.cam_list.children:
            if isinstance(row, CameraRow):
                row.source_spinner.values = ["Custom/URL"] + self.detected_usb

    def add_camera_row(self, source="", height="200", angle="30"):
        row = CameraRow(source=source, height=height, angle=angle, usb_list=self.detected_usb)
        self.cam_list.add_widget(row)

    def save_config(self, instance=None):
        cameras = []
        for row in self.cam_list.children:
            if isinstance(row, CameraRow):
                src = row.get_source()
                if src != "":
                    cameras.append({
                        "source": src,
                        "height_cm": float(row.height_input.text or 200),
                        "tilt_angle": float(row.angle_input.text or 0)
                    })

        config_data = {
            "discord_guild_ids": [g.strip() for g in self.guild_input.text.split(",") if g.strip()],
            "cameras": cameras
        }

        with open(CONFIG_FILE, "w") as f:
            json.dump(config_data, f, indent=4)
        print("Config Saved.")

    def load_config(self):
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r") as f:
                data = json.load(f)
                self.guild_input.text = ", ".join(data.get("discord_guild_ids", []))
                for cam in reversed(data.get("cameras", [])):
                    self.add_camera_row(cam['source'], cam['height_cm'], cam['tilt_angle'])
        if not self.cam_list.children:
            self.add_camera_row()

class UserIDApp(App):
    def build(self): return IDManager()

if __name__ == "__main__":
    UserIDApp().run()