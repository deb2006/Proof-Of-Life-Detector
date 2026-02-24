import cv2
import numpy as np
from typing import Dict
import config

# Try to import MediaPipe; if unavailable, use a degraded OpenCV Haar-cascade fallback
try:
    import mediapipe as mp
    MEDIAPIPE_AVAILABLE = True
except Exception:
    MEDIAPIPE_AVAILABLE = False


if MEDIAPIPE_AVAILABLE:
    class LivenessDetector:
        def __init__(self):
            self.mp_face_mesh = mp.solutions.face_mesh
            self.face_mesh = self.mp_face_mesh.FaceMesh(
                max_num_faces=1,
                refine_landmarks=True,
                min_detection_confidence=0.5,
                min_tracking_confidence=0.5
            )

            # Eye landmarks for blink detection
            self.LEFT_EYE = [362, 385, 387, 263, 373, 380]
            self.RIGHT_EYE = [33, 160, 158, 133, 153, 144]

            # State tracking
            self.blink_count = 0
            self.head_nod_count = 0
            self.previous_face_y = None
            self.eye_closed_frames = 0
            self.eye_open_frames = 0
            self.last_y_dir = 0

        def calculate_ear(self, eye_landmarks) -> float:
            v1 = np.linalg.norm(eye_landmarks[1] - eye_landmarks[5])
            v2 = np.linalg.norm(eye_landmarks[2] - eye_landmarks[4])
            h = np.linalg.norm(eye_landmarks[0] - eye_landmarks[3])
            ear = (v1 + v2) / (2.0 * h)
            return ear

        def detect_blink(self, landmarks) -> bool:
            left_eye_pts = np.array([[landmarks[i].x, landmarks[i].y] for i in self.LEFT_EYE])
            right_eye_pts = np.array([[landmarks[i].x, landmarks[i].y] for i in self.RIGHT_EYE])

            left_ear = self.calculate_ear(left_eye_pts)
            right_ear = self.calculate_ear(right_eye_pts)

            avg_ear = (left_ear + right_ear) / 2.0

            blink_detected = False
            if avg_ear < config.BLINK_THRESHOLD:
                self.eye_closed_frames += 1
                self.eye_open_frames = 0
            else:
                if self.eye_closed_frames >= 2:
                    blink_detected = True
                    self.blink_count += 1
                self.eye_open_frames += 1
                self.eye_closed_frames = 0

            return blink_detected

        def detect_head_nod(self, landmarks) -> bool:
            """Detect head nod (vertical Y motion of face center)"""
            nose_y = landmarks[1].y
            nod_detected = False

            if self.previous_face_y is not None:
                dy = nose_y - self.previous_face_y
                if abs(dy) > 0.02:
                    y_dir = 1 if dy > 0 else -1
                    if self.last_y_dir != 0 and y_dir != self.last_y_dir:
                        nod_detected = True
                        self.head_nod_count += 1
                    self.last_y_dir = y_dir

            self.previous_face_y = nose_y
            return nod_detected

        def verify_liveness(self, frame: np.ndarray) -> Dict:
            rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            results = self.face_mesh.process(rgb_frame)

            response = {
                "face_detected": False,
                "blink_detected": False,
                "head_nod_detected": False,
                "blink_count": self.blink_count,
                "head_nod_count": self.head_nod_count,
                "liveness_verified": False
            }

            if results.multi_face_landmarks:
                face_landmarks = results.multi_face_landmarks[0]
                response["face_detected"] = True

                blink = self.detect_blink(face_landmarks.landmark)
                response["blink_detected"] = blink

                nod = self.detect_head_nod(face_landmarks.landmark)
                response["head_nod_detected"] = nod

                if (self.blink_count >= config.MIN_BLINKS_REQUIRED and 
                        self.head_nod_count >= 1):
                    response["liveness_verified"] = True

            return response

        def reset(self):
            self.blink_count = 0
            self.head_nod_count = 0
            self.previous_face_y = None
            self.eye_closed_frames = 0
            self.eye_open_frames = 0
            self.last_y_dir = 0

else:
    # Degraded fallback using OpenCV Haar cascades (works without MediaPipe)
    class LivenessDetector:
        def __init__(self):
            self.face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
            self.eye_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_eye.xml')
            self.blink_count = 0
            self.head_nod_count = 0
            self.prev_face_center = None
            self.closed_eye_frames = 0
            self.open_eye_frames = 0
            self.last_y_dir = 0

        def verify_liveness(self, frame: np.ndarray) -> Dict:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = self.face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(80, 80))

            response = {
                "face_detected": False,
                "blink_detected": False,
                "head_nod_detected": False,
                "blink_count": self.blink_count,
                "head_nod_count": self.head_nod_count,
                "liveness_verified": False
            }

            if len(faces) > 0:
                x, y, w, h = faces[0]
                response["face_detected"] = True

                roi_gray = gray[y:y + h, x:x + w]
                eyes = self.eye_cascade.detectMultiScale(roi_gray)

                # Simple blink heuristic: if no eyes detected for a few frames, count as a blink
                if len(eyes) == 0:
                    self.closed_eye_frames += 1
                    self.open_eye_frames = 0
                else:
                    if self.closed_eye_frames >= 2:
                        response["blink_detected"] = True
                        self.blink_count += 1
                    self.open_eye_frames += 1
                    self.closed_eye_frames = 0

                # Head nod: compare Y position of face
                cy = y + h / 2
                nod_detected = False
                if self.prev_face_center is not None:
                    dy = cy - self.prev_face_center[1]
                    if abs(dy) > (h * 0.1):  # 10% of face height
                        y_dir = 1 if dy > 0 else -1
                        if self.last_y_dir != 0 and y_dir != self.last_y_dir:
                            nod_detected = True
                            self.head_nod_count += 1
                        self.last_y_dir = y_dir

                self.prev_face_center = (x + w / 2, cy)
                response["head_nod_detected"] = nod_detected

                if (self.blink_count >= config.MIN_BLINKS_REQUIRED and
                        self.head_nod_count >= 1):
                    response["liveness_verified"] = True

            return response

        def reset(self):
            self.blink_count = 0
            self.head_nod_count = 0
            self.prev_face_center = None
            self.closed_eye_frames = 0
            self.open_eye_frames = 0
            self.last_y_dir = 0
