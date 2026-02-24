import cv2
import numpy as np
from typing import Dict
import config

try:
    import mediapipe as mp
    MEDIAPIPE_HANDS = True
except Exception:
    MEDIAPIPE_HANDS = False

# Optical flow for motion detection
lk_params = dict(winSize=(15, 15), maxLevel=2, 
                 criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 10, 0.03))


if MEDIAPIPE_HANDS:
    class GestureDetector:
        def __init__(self):
            self.mp_hands = mp.solutions.hands
            self.hands = self.mp_hands.Hands(static_image_mode=False,
                                              max_num_hands=1,
                                              min_detection_confidence=0.5,
                                              min_tracking_confidence=0.5)
            self.prev_x = None
            self.wave_count = 0
            self.last_dir = 0

        def detect_gesture(self, frame: np.ndarray) -> Dict:
            """Detect hand wave by observing horizontal movement of the hand across frames."""
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = self.hands.process(rgb)
            result = {"gesture_detected": False, "gesture": None, "wave_count": self.wave_count}

            if res.multi_hand_landmarks:
                lm = res.multi_hand_landmarks[0].landmark
                # use wrist (0) x coordinate as hand position
                curr_x = lm[0].x

                if self.prev_x is not None:
                    dx = curr_x - self.prev_x
                    if abs(dx) > 0.03:
                        dir = 1 if dx > 0 else -1
                        if self.last_dir != 0 and dir != self.last_dir:
                            self.wave_count += 1
                        self.last_dir = dir

                self.prev_x = curr_x

                if self.wave_count >= 2:
                    result["gesture_detected"] = True
                    result["gesture"] = "wave"
                    result["wave_count"] = self.wave_count

            return result

        def verify_gesture(self, frame: np.ndarray, required_gesture: str) -> Dict:
            res = self.detect_gesture(frame)
            verified = res.get("gesture_detected", False) and res.get("gesture") == required_gesture
            return {**res, "required_gesture": required_gesture, "gesture_verified": verified}

else:
    # Fallback: use optical flow to detect hand motion (works without face detection)
    class GestureDetector:
        def __init__(self):
            self.prev_gray = None
            self.wave_count = 0
            self.last_dir = 0
            self.motion_sum = 0
            self.frame_count = 0

        def detect_gesture(self, frame: np.ndarray) -> Dict:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (5, 5), 0)
            
            result = {"gesture_detected": False, "gesture": None, "wave_count": self.wave_count}
            
            if self.prev_gray is not None:
                # Compute optical flow
                flow = cv2.calcOpticalFlowFarneback(
                    self.prev_gray, gray, None, 0.5, 3, 15, 3, 5, 1.2, 0
                )
                
                # Get horizontal (x) component of flow in the upper half (where hand typically is)
                h, w = flow.shape[:2]
                upper_half = flow[:h//2, :]
                
                # Average horizontal motion (positive = right, negative = left)
                avg_horiz_flow = np.mean(upper_half[:, :, 0])
                self.motion_sum += avg_horiz_flow
                self.frame_count += 1
                
                # Detect direction change every ~5 frames
                if self.frame_count >= 5:
                    if abs(self.motion_sum) > 2:  # significant motion threshold
                        dir = 1 if self.motion_sum > 0 else -1
                        # Direction change = wave motion
                        if self.last_dir != 0 and dir != self.last_dir:
                            self.wave_count += 1
                        self.last_dir = dir
                    self.motion_sum = 0
                    self.frame_count = 0
                
                if self.wave_count >= 2:
                    result["gesture_detected"] = True
                    result["gesture"] = "wave"
                    result["wave_count"] = self.wave_count
            
            self.prev_gray = gray
            return result

        def verify_gesture(self, frame: np.ndarray, required_gesture: str) -> Dict:
            res = self.detect_gesture(frame)
            verified = res.get("gesture_detected", False) and res.get("gesture") == required_gesture
            return {**res, "required_gesture": required_gesture, "gesture_verified": verified}
