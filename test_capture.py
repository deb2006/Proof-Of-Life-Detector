import cv2
import base64
import requests
import json

cap = cv2.VideoCapture(0)
ret, frame = cap.read()
cap.release()
if not ret:
    print('No camera frame captured')
    exit(1)

# resize
frame = cv2.resize(frame, (320, 240))
_, buf = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
b64 = base64.b64encode(buf.tobytes()).decode('ascii')
data_url = 'data:image/jpeg;base64,' + b64

payload = {'image': data_url, 'session_id': 'test-session'}
try:
    r = requests.post('http://127.0.0.1:8000/api/check-frame', json=payload, timeout=10)
    print('Status code:', r.status_code)
    print(r.text)
except Exception as e:
    print('Request error:', e)
