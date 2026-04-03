import cv2
import numpy as np
import math
from ultralytics import YOLO

# ---------------- CONFIG -----------------
MODEL_PATH = "yolo12n.pt"
model = YOLO(MODEL_PATH)

# Same constants as before to ensure compatibility
FALL_RATIO_THRESHOLD = 0.8 # New robust ratio (Width/Height)

def is_on_furniture(person_box, furniture_boxes):
    """Checks if the person is overlapping with a bed, sofa, or chair."""
    px1, py1, px2, py2 = person_box
    for fx1, fy1, fx2, fy2 in furniture_boxes:
        # Calculate intersection
        ix1 = max(px1, fx1)
        iy1 = max(py1, fy1)
        ix2 = min(px2, fx2)
        iy2 = min(py2, fy2)
        
        if ix1 < ix2 and iy1 < iy2:
            intersection_area = (ix2 - ix1) * (iy2 - iy1)
            person_area = (px2 - px1) * (py2 - py1)
            # If more than 40% of the person is 'inside' the furniture
            if (intersection_area / person_area) > 0.4:
                return True
    return False

velocity_cache = {}

def detect(frame, cam_config=None):
    global velocity_cache
    
    # 1. Pull Physics from Config
    H_cam = cam_config.get("height_cm", 200) if cam_config else 200
    theta_deg = cam_config.get("tilt_angle", 45) if cam_config else 45
    theta_rad = math.radians(theta_deg)
    
    # Static Camera Parameters (Assuming standard 60-70 degree FOV)
    frame_h, frame_w = frame.shape[:2]
    
    results = model(frame, verbose=False, imgsz=320, classes=[0, 56, 57, 59])
    annotated = frame.copy()
    actually_fallen = False
    
    people = []
    furniture = []
    for r in results:
        for box in r.boxes:
            cls = int(box.cls[0])
            coords = list(map(int, box.xyxy[0]))
            if cls == 0: people.append(coords)
            else: furniture.append(coords)

    for i, p_box in enumerate(people):
        x1, y1, x2, y2 = p_box
        w, h_meas = x2 - x1, y2 - y1
        pid = f"c_{cam_config.get('source', 0)}_{i}"

        # --- MATH 1: EXPECTED STANDING HEIGHT (The 'Triangle' Fix) ---
        # We calculate the angle of the feet relative to the floor.
        # This tells us how 'far' they are.
        rel_pos = (y2 / frame_h) # 1.0 at bottom, 0.0 at top
        
        # Expected Height Factor: As they get closer to the bottom, 
        # a standing person must occupy more vertical pixels.
        # We use the Cosine of the tilt to scale the perspective.
        expected_min_h = (frame_h * 0.35) * rel_pos * (1.0 / (math.cos(theta_rad) + 0.1))
        
        # --- MATH 2: RATIO & VELOCITY ---
        # Horizontal check (Standard fall)
        ratio_score = w / (h_meas + 1e-6)
        
        # Impact check (Sudden drop)
        is_dropping = False
        if pid in velocity_cache:
            if (y1 - velocity_cache[pid]) > (frame_h * 0.18):
                is_dropping = True
        velocity_cache[pid] = y1

        # --- MATH 3: FURNITURE OVERLAP ---
        on_furniture = False
        for f_box in furniture:
            fx1, fy1, fx2, fy2 = f_box
            # Intersection Calculation
            ix1, iy1 = max(x1, fx1), max(y1, fy1)
            ix2, iy2 = min(x2, fx2), min(y2, fy2)
            if ix1 < ix2 and iy1 < iy2:
                if ((ix2 - ix1) * (iy2 - iy1)) / (w * h_meas) > 0.4:
                    on_furniture = True
                    break

        # --- THE FINAL VERDICT ---
        # A fall is triggered if:
        # A) They are WIDE (Side-ways fall)
        # B) They are TOO SHORT for their position (The 'Triangle' / Parallel fall)
        # C) They DROPPED FAST and are now low on the screen (Vertical collapse)
        
        is_too_short = h_meas < (expected_min_h * 0.6)
        is_on_floor_level = y2 > (frame_h * 0.5)

        if (ratio_score > 0.85 or (is_too_short and is_on_floor_level) or is_dropping) and not on_furniture:
            status = "FALL DETECTED"
            color = (0, 0, 255)
            actually_fallen = True
        elif on_furniture:
            status = "Resting"
            color = (255, 255, 0)
        else:
            status = "Stable"
            color = (0, 255, 0)

        # Drawing
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
        cv2.putText(annotated, f"{status} (R:{ratio_score:.1f})", (x1, y1 - 10), 
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)

    return actually_fallen, {"people": people}, annotated, None

def check_person_fall(info, frame, keypoints=None):
    """
    STAYS THE SAME: For compatibility with older vdoserver logic.
    Since 'detect' now handles the logic, we just return the state from info.
    """
    for p in info.get("person", []):
        if p['score'] > FALL_RATIO_THRESHOLD and not p['on_furniture']:
            return True
    return False

# ---------------- TEST -----------------
if __name__ == "__main__":
    frame = cv2.imread("hq722.jpg")
    fallen, info, annotated, keypoints = detect(frame)
    print("Fall detected:", fallen)
    print("Detection info:", info)
    print("Keypoints:", keypoints)
    cv2.imshow("Annotated", annotated)
    cv2.waitKey(0)
    cv2.destroyAllWindows()
