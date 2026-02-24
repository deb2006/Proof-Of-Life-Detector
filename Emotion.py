import cv2
import numpy as np
from typing import Dict
import config

try:
    from deepface import DeepFace
    DEEPFACE_AVAILABLE = True
except Exception:
    DEEPFACE_AVAILABLE = False


if DEEPFACE_AVAILABLE:
    class EmotionDetector:
        def __init__(self):
            self.last_emotion = None
            self.emotion_confidence = 0.0

        def detect_emotion(self, frame: np.ndarray) -> Dict:
            response = {
                "emotion_detected": False,
                "dominant_emotion": None,
                "confidence": 0.0,
                "all_emotions": {}
            }
            try:
                result = DeepFace.analyze(
                    frame,
                    actions=['emotion'],
                    enforce_detection=False,
                    detector_backend='opencv'
                )
                if isinstance(result, list):
                    result = result[0]

                emotions = result.get('emotion', {})
                dominant_emotion = result.get('dominant_emotion', '').lower()

                if dominant_emotion:
                    confidence = emotions.get(dominant_emotion.capitalize(), 0) / 100.0
                    response["emotion_detected"] = True
                    response["dominant_emotion"] = dominant_emotion
                    response["confidence"] = confidence
                    response["all_emotions"] = {k.lower(): v/100.0 for k, v in emotions.items()}
                    self.last_emotion = dominant_emotion
                    self.emotion_confidence = confidence
            except Exception as e:
                print(f"Emotion detection error: {e}")

            return response

        def verify_emotion(self, frame: np.ndarray, required_emotion: str) -> Dict:
            emotion_result = self.detect_emotion(frame)
            verified = False
            if (emotion_result["emotion_detected"] and
                    emotion_result["dominant_emotion"] == required_emotion.lower() and
                    emotion_result["confidence"] >= config.EMOTION_CONFIDENCE_THRESHOLD):
                verified = True

            return {
                **emotion_result,
                "required_emotion": required_emotion,
                "emotion_verified": verified
            }

else:
    # Degraded fallback: use Haar cascade smile detector (approximate)
    class EmotionDetector:
        def __init__(self):
            self.face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
            self.smile_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_smile.xml')
            self.last_emotion = None
            self.emotion_confidence = 0.0

        def detect_emotion(self, frame: np.ndarray) -> Dict:
            response = {
                "emotion_detected": False,
                "dominant_emotion": None,
                "confidence": 0.0,
                "all_emotions": {}
            }

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = self.face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(80, 80))

            if len(faces) > 0:
                x, y, w, h = faces[0]
                roi_gray = gray[y:y + h, x:x + w]
                smiles = self.smile_cascade.detectMultiScale(roi_gray, scaleFactor=1.7, minNeighbors=20)

                if len(smiles) > 0:
                    response["emotion_detected"] = True
                    response["dominant_emotion"] = "happy"
                    response["confidence"] = 0.6
                    response["all_emotions"] = {"happy": 0.6}
                    self.last_emotion = "happy"
                    self.emotion_confidence = 0.6

            return response

        def verify_emotion(self, frame: np.ndarray, required_emotion: str) -> Dict:
            emotion_result = self.detect_emotion(frame)
            verified = False
            if (emotion_result["emotion_detected"] and
                    emotion_result["dominant_emotion"] == required_emotion.lower() and
                    emotion_result["confidence"] >= config.EMOTION_CONFIDENCE_THRESHOLD):
                verified = True

            return {
                **emotion_result,
                "required_emotion": required_emotion,
                "emotion_verified": verified
            }
