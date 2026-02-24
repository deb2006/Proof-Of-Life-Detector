from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import cv2
import numpy as np
import base64
import json
from datetime import datetime
import asyncio

import config
from Challenge import challenge_manager
from Liveness import LivenessDetector

from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from jose import jwt
import os
import time

# Initialize FastAPI app
app = FastAPI()

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global detector instances per connection
detectors = {}

# Serve frontend static files at /static (open http://localhost:8000/static/index.html)
app.mount("/static", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="static")


class CheckFrameRequest(BaseModel):
    image: str
    session_id: str


@app.post("/api/check-frame")
async def api_check_frame(payload: CheckFrameRequest):
    """Endpoint used by the frontend to send a camera frame and receive liveness/emotion status."""
    image_b64 = payload.image
    session_id = payload.session_id

    # decode base64 image
    try:
        if "," in image_b64:
            _, b64data = image_b64.split(",", 1)
        else:
            b64data = image_b64

        frame_data = base64.b64decode(b64data)
        nparr = np.frombuffer(frame_data, np.uint8)
        frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid image data: {e}")

    # create detectors for session if needed
    if session_id not in detectors:
        detectors[session_id] = {
            "liveness": LivenessDetector()
        }

    liveness_detector = detectors[session_id]["liveness"]

    liveness_result = liveness_detector.verify_liveness(frame)

    blink_count = liveness_result.get("blink_count", 0)
    blinks_completed = blink_count >= config.MIN_BLINKS_REQUIRED

    nod_completed = liveness_result.get("head_nod_detected", False)

    all_completed = blinks_completed and nod_completed

    status = {
        "blink_count": blink_count,
        "blinks_completed": blinks_completed,
        "nod_completed": nod_completed,
        "all_completed": all_completed
    }

    # store last liveness result for session so /api/verify can access it
    detectors[session_id]["last_result"] = liveness_result

    return JSONResponse({"result": liveness_result, "status": status})


@app.post("/api/verify")
async def api_verify(payload: dict):
    session_id = payload.get("session_id")
    if not session_id or session_id not in detectors:
        raise HTTPException(status_code=400, detail="Invalid or unknown session_id")

    liveness_detector = detectors[session_id]["liveness"]
    last_result = detectors[session_id].get("last_result", {})

    blink_ok = liveness_detector.blink_count >= config.MIN_BLINKS_REQUIRED
    nod_ok = liveness_detector.head_nod_count >= 1

    if not (blink_ok and nod_ok):
        return JSONResponse({"verified": False, "message": "Checks not completed"})

    secret = os.getenv("SECRET_KEY", config.SECRET_KEY)
    now = int(time.time())
    token_payload = {
        "user_id": "verified_human",
        "issued_at": now,
        "expires_at": now + config.TOKEN_VALIDITY_SECONDS,
        "proof_level": "liveness_verified"
    }

    token = jwt.encode(token_payload, secret, algorithm="HS256")

    return {"verified": True, "token": token}

@app.get("/")
async def root():
    return {"status": "Proof of Life API", "version": "1.0.0"}

@app.get("/challenge")
async def create_challenge():
    """Generate new verification challenge"""
    challenge = challenge_manager.create_challenge()
    
    return {
        "challenge_id": challenge["challenge_id"],
        "nonce": challenge["nonce"],
        "required_gesture": challenge.get("required_gesture", "thumbs_up"),
        "expires_at": challenge["expires_at"].isoformat(),
        "validity_seconds": config.CHALLENGE_EXPIRY_SECONDS
    }

@app.get("/challenge/{challenge_id}")
async def get_challenge_status(challenge_id: str):
    """Get challenge verification status"""
    challenge = challenge_manager.get_challenge(challenge_id)
    
    if not challenge:
        raise HTTPException(status_code=404, detail="Challenge not found")
    
    if challenge_manager.is_expired(challenge_id):
        raise HTTPException(status_code=410, detail="Challenge expired")
    
    return {
        "challenge_id": challenge_id,
        "status": challenge["status"],
        "verifications": challenge["verifications"],
        "expires_at": challenge["expires_at"].isoformat()
    }

# Voice verification endpoint removed: this deployment uses only blink + thumbs-up challenges.

@app.post("/mint/{challenge_id}")
async def mint_token(challenge_id: str, user_address: str):
    """Mint blockchain access token"""
    challenge = challenge_manager.get_challenge(challenge_id)
    
    if not challenge:
        raise HTTPException(status_code=404, detail="Challenge not found")
    
    if challenge["status"] != "verified":
        raise HTTPException(status_code=400, detail="Challenge not fully verified")
    # Blockchain minting not enabled in local run (web3 not installed).
    raise HTTPException(status_code=501, detail="Blockchain minting disabled in local mode")

@app.websocket("/ws/verify/{challenge_id}")
async def websocket_verify(websocket: WebSocket, challenge_id: str):
    """WebSocket endpoint for real-time verification"""
    await websocket.accept()
    
    challenge = challenge_manager.get_challenge(challenge_id)
    if not challenge:
        await websocket.send_json({"error": "Challenge not found"})
        await websocket.close()
        return
    
    # Initialize detectors for this session
    liveness_detector = LivenessDetector()
    gesture_detector = GestureDetector()
    
    try:
        while True:
            # Receive frame data
            data = await websocket.receive_json()
            
            if data.get("type") == "frame":
                # Decode base64 frame
                frame_data = base64.b64decode(data["frame"].split(",")[1])
                nparr = np.frombuffer(frame_data, np.uint8)
                frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                
                # Verify liveness
                liveness_result = liveness_detector.verify_liveness(frame)
                
                # Verify gesture
                gesture_result = gesture_detector.verify_gesture(frame, challenge.get("required_gesture", "thumbs_up"))

                # Update challenge verifications
                if liveness_result["liveness_verified"]:
                    challenge_manager.update_verification(challenge_id, "liveness", True)

                if gesture_result.get("gesture_verified"):
                    challenge_manager.update_verification(challenge_id, "gesture", True)

                # Send status update
                updated_challenge = challenge_manager.get_challenge(challenge_id)

                response = {
                    "type": "verification_update",
                    "liveness": liveness_result,
                    "gesture": gesture_result,
                    "verifications": updated_challenge["verifications"],
                    "status": updated_challenge["status"],
                    "timestamp": datetime.utcnow().isoformat()
                }
                
                await websocket.send_json(response)
            
            elif data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    
    except WebSocketDisconnect:
        print(f"WebSocket disconnected for challenge {challenge_id}")
    except Exception as e:
        print(f"WebSocket error: {e}")
        await websocket.send_json({"error": str(e)})
    finally:
        # Cleanup
        liveness_detector.reset()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=config.HOST, port=config.PORT)
