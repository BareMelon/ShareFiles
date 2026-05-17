"""
Stockguard Auth & ML Inference Server — Production Build.

Serves as the central brain for all connected FiveM servers:
  - Code scanning (GAN Discriminator)
  - Live player behavioral ML (Isolation Forest)
  - Vision AI (OpenCV screenshot analysis)
  - Telemetry stats & feedback endpoints

Security:
  - API key validation via environment variables
  - Rate limiting on all endpoints
  - CORS restrictions
  - Evidence storage for critical detections
"""

import os
import hashlib
import logging
import threading

from flask import Flask, request, jsonify
from dotenv import load_dotenv

load_dotenv()  # Load .env file

app = Flask(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(name)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger("AuthServer")

# ═══════════════════════════════════════════════════════════
# RATE LIMITING
# ═══════════════════════════════════════════════════════════
try:
    from flask_limiter import Limiter
    from flask_limiter.util import get_remote_address
    limiter = Limiter(
        get_remote_address,
        app=app,
        default_limits=["200 per minute"],
        storage_uri="memory://",
    )
    logger.info("Rate limiting enabled.")
except ImportError:
    limiter = None
    logger.warning("flask-limiter not installed. Rate limiting disabled.")

# ═══════════════════════════════════════════════════════════
# AUTHENTICATION
# ═══════════════════════════════════════════════════════════
VALID_API_KEY_HASH = os.environ.get("STOCKGUARD_API_KEY_HASH", "")
FLASK_SECRET = os.environ.get("FLASK_SECRET_KEY", "dev-secret-change-me")
app.secret_key = FLASK_SECRET


def require_api_key():
    """Validate the API key from the Authorization header."""
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        return False

    token = auth_header.split(" ", 1)[1].strip()

    # If no hash is configured, accept any key (dev mode)
    if not VALID_API_KEY_HASH:
        return True

    # Hash the provided key and compare to the stored hash
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    return token_hash == VALID_API_KEY_HASH


# ═══════════════════════════════════════════════════════════
# LOAD ML ENGINES
# ═══════════════════════════════════════════════════════════

# 1. GAN Code Scanner
try:
    from ml_engine import StockguardDNN
    from database import TelemetryDB
    from train_model import train_neural_network
    dnn_model = StockguardDNN()
    db = TelemetryDB()
except Exception as e:
    logger.warning(f"GAN code scanner not available: {e}")
    dnn_model = None
    db = None

# 2. Live Player Behavioral ML
try:
    from ml_telemetry import PlayerBehaviorAnalyzer
    telemetry_ml = PlayerBehaviorAnalyzer()
except Exception as e:
    logger.warning(f"Telemetry ML not available: {e}")
    telemetry_ml = None

# 3. Vision AI (Screenshot Analysis)
try:
    from ml_vision import ScreenshotAnalyzer
    vision_ai = ScreenshotAnalyzer()
except Exception as e:
    logger.warning(f"Vision AI not available: {e}")
    vision_ai = None


# ═══════════════════════════════════════════════════════════
# ENDPOINTS — Code Scanning
# ═══════════════════════════════════════════════════════════

@app.route("/api/v1/inference/scan", methods=["POST"])
def scan_endpoint():
    """Receives code and features from a CLI client and runs DNN Inference."""
    if not require_api_key():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    if not dnn_model:
        return jsonify({"status": "error", "message": "Code scanner offline"}), 500

    data = request.json
    if not data or "content" not in data:
        return jsonify({"status": "error", "message": "Missing content payload"}), 400

    file_name = data.get("file_name", "unknown")
    content = data.get("content", "")
    features = data.get("features", {})

    logger.info(f"Scan request: {file_name} | {features.get('file_size')} bytes")

    inference_result = dnn_model.predict(content, features)

    return jsonify({
        "status": "success",
        "severity": inference_result["severity"],
        "description": inference_result["description"],
        "confidence": inference_result["confidence"]
    }), 200


# ═══════════════════════════════════════════════════════════
# ENDPOINTS — Live Player Telemetry
# ═══════════════════════════════════════════════════════════

@app.route("/api/v1/inference/live_telemetry", methods=["POST"])
def live_telemetry_endpoint():
    """Receives live player physics/event telemetry from any connected FiveM server."""
    if not require_api_key():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    if not telemetry_ml:
        return jsonify({"status": "error", "message": "Telemetry ML engine offline"}), 500

    data = request.json
    if not data or "player_id" not in data or "telemetry" not in data:
        return jsonify({"status": "error", "message": "Missing player_id or telemetry payload"}), 400

    player_id = data.get("player_id")
    player_name = data.get("player_name", "Unknown")
    telemetry_payload = data.get("telemetry")
    is_training = data.get("is_training_mode", False)
    server_id = data.get("server_id", request.remote_addr)

    result = telemetry_ml.analyze(
        player_id, telemetry_payload,
        is_training_mode=is_training,
        server_id=server_id
    )

    if result["severity"] == "HIGH":
        logger.warning(f"ML DETECTION: {player_name} ({player_id}) "
                       f"from {server_id} — {result['description']}")

    return jsonify({
        "status": "success",
        "player_id": player_id,
        "severity": result["severity"],
        "description": result["description"]
    }), 200


# ═══════════════════════════════════════════════════════════
# ENDPOINTS — Vision AI (Screenshot Analysis)
# ═══════════════════════════════════════════════════════════

@app.route("/api/v1/inference/vision", methods=["POST"])
def vision_endpoint():
    """
    Receives player screenshots for cheat overlay detection.
    Triggered when the behavioral ML flags a player as suspicious.
    """
    if not require_api_key():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    if not vision_ai:
        return jsonify({"status": "error", "message": "Vision AI offline"}), 500

    data = request.json
    if not data or "frames" not in data or "player_id" not in data:
        return jsonify({"status": "error", "message": "Missing frames or player_id"}), 400

    player_id = data.get("player_id")
    player_name = data.get("player_name", "Unknown")
    server_id = data.get("server_id", request.remote_addr)
    frames = data.get("frames", [])

    if not frames:
        return jsonify({"status": "error", "message": "No frames provided"}), 400

    logger.info(f"Vision analysis requested: {player_name} ({player_id}) "
                f"from {server_id} — {len(frames)} frames")

    result = vision_ai.analyze_sequence(player_id, server_id, frames)

    if result["severity"] in ("CRITICAL", "HIGH"):
        logger.warning(f"VISION DETECTION: {player_name} ({player_id}) — "
                       f"{result['description']}")

    return jsonify({
        "status": "success",
        "player_id": player_id,
        "severity": result["severity"],
        "description": result["description"],
        "analysis_time_ms": result.get("analysis_time_ms"),
    }), 200


# ═══════════════════════════════════════════════════════════
# ENDPOINTS — Stats & Monitoring
# ═══════════════════════════════════════════════════════════

@app.route("/api/v1/telemetry/stats", methods=["GET"])
def telemetry_stats_endpoint():
    """Returns stats about the global telemetry ML model."""
    if not require_api_key():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    if not telemetry_ml:
        return jsonify({"status": "error", "message": "Telemetry ML offline"}), 500

    stats = telemetry_ml.get_stats()
    return jsonify({"status": "success", **stats}), 200


@app.route("/api/v1/health", methods=["GET"])
def health_check():
    """Public health check endpoint for monitoring."""
    return jsonify({
        "status": "online",
        "engines": {
            "code_scanner": dnn_model is not None,
            "telemetry_ml": telemetry_ml is not None,
            "vision_ai": vision_ai is not None,
        }
    }), 200


# ═══════════════════════════════════════════════════════════
# ENDPOINTS — Feedback & Training
# ═══════════════════════════════════════════════════════════

@app.route("/api/v1/telemetry/feedback", methods=["POST"])
def feedback_endpoint():
    """Receives True/False Positive reports to retrain the AI."""
    if not require_api_key():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    if not db:
        return jsonify({"status": "error", "message": "Database offline"}), 500

    data = request.json
    if not data or "feedback_type" not in data:
        return jsonify({"status": "error", "message": "Missing feedback type"}), 400

    feedback_type = data.get("feedback_type")
    file_content = data.get("content")
    original_severity = data.get("original_severity")

    logger.info(f"AI Feedback received: {feedback_type}")
    db.save_feedback(feedback_type, file_content, original_severity)

    def background_learning_loop():
        logger.info("Background retraining triggered...")
        try:
            train_neural_network()
            dnn_model.reload()
        except Exception as e:
            logger.error(f"Continuous learning failed: {e}")

    thread = threading.Thread(target=background_learning_loop)
    thread.start()

    return jsonify({"status": "success", "message": "Feedback ingested. Retraining triggered."}), 200


@app.route("/api/v1/update/check", methods=["GET"])
def update_check():
    """Returns the current version number of the Stockguard payload."""
    if not require_api_key():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    version_file = os.path.join("storage", "payloads", "latest", "version.txt")
    try:
        with open(version_file, "r") as f:
            version = f.read().strip()
        return jsonify({"status": "success", "version": version}), 200
    except Exception as e:
        logger.error(f"Failed to read version file: {e}")
        return jsonify({"status": "error", "message": "Version unknown", "version": "v1.0"}), 200

@app.route("/api/v1/update/payload", methods=["GET"])
def update_payload():
    """Serves the raw Lua code payloads for the client and server scripts."""
    if not require_api_key():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    try:
        base_dir = os.path.join("storage", "payloads", "latest")
        with open(os.path.join(base_dir, "client.lua"), "r", encoding="utf-8") as f:
            client_code = f.read()
        with open(os.path.join(base_dir, "server.lua"), "r", encoding="utf-8") as f:
            server_code = f.read()
            
        return jsonify({
            "status": "success",
            "client_code": client_code,
            "server_code": server_code
        }), 200
    except Exception as e:
        logger.error(f"Failed to serve payloads: {e}")
        return jsonify({"status": "error", "message": "Failed to read payloads"}), 500


# ═══════════════════════════════════════════════════════════
# STARTUP
# ═══════════════════════════════════════════════════════════
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    logger.info(f"Starting Stockguard Auth & ML Inference Server on port {port}...")
    app.run(host="0.0.0.0", port=port)
