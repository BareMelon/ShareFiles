"""
Stockguard Global Telemetry ML Engine.

Centralized Isolation Forest that learns from ALL connected servers.
Every FiveM server running stockguard-live feeds telemetry into ONE
global model on the VPS. The more servers connected, the smarter it gets.

Architecture:
  - All telemetry samples are saved to a persistent buffer on disk
  - The model auto-retrains every RETRAIN_INTERVAL samples
  - Every server benefits from every other server's data instantly
"""

import os
import json
import time
import logging
import threading
import joblib
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

logger = logging.getLogger("Telemetry_ML")

MODEL_PATH = "checkpoints/isolation_forest.pkl"
SCALER_PATH = "checkpoints/telemetry_scaler.pkl"
BUFFER_PATH = "dataset/telemetry_buffer.json"
STATS_PATH  = "dataset/telemetry_stats.json"

RETRAIN_INTERVAL = 5000        # Auto-retrain every N new samples
MIN_TRAIN_SAMPLES = 200        # Minimum before first training
MAX_BUFFER_SIZE = 500000       # Cap the buffer at 500k samples

# Feature names in exact order they are extracted
FEATURE_NAMES = [
    "velocity", "z_delta", "teleport_dist", "heading_delta",
    "health_delta", "health", "armor", "weapon_changed",
    "nearby_vehicles", "nearby_peds", "nearby_objects", "nearby_total",
    "events_per_sec", "is_in_vehicle", "is_falling", "is_ragdoll",
    "coord_x", "coord_y", "coord_z",
]


class PlayerBehaviorAnalyzer:
    """
    Global ML Engine for Live Player Telemetry.
    Aggregates data from ALL connected FiveM servers into one model.
    """

    def __init__(self):
        self.model = None
        self.scaler = None
        self.telemetry_buffer = []
        self.samples_since_last_train = 0
        self.total_samples = 0
        self.connected_servers = set()
        self._lock = threading.Lock()
        self._load_buffer()
        self._load_model()
        self._load_stats()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def _load_model(self):
        try:
            if os.path.exists(MODEL_PATH) and os.path.exists(SCALER_PATH):
                self.model = joblib.load(MODEL_PATH)
                self.scaler = joblib.load(SCALER_PATH)
                logger.info("Global Telemetry ML Model loaded.")
            else:
                logger.info("No global model found. Starting in gathering mode.")
        except Exception as e:
            logger.error(f"Failed to load model: {e}")

    def _save_model(self):
        try:
            os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
            joblib.dump(self.model, MODEL_PATH)
            joblib.dump(self.scaler, SCALER_PATH)
            logger.info("Global Telemetry ML Model saved.")
        except Exception as e:
            logger.error(f"Failed to save model: {e}")

    def _load_buffer(self):
        """Load the persistent telemetry buffer from disk."""
        try:
            if os.path.exists(BUFFER_PATH):
                with open(BUFFER_PATH, "r") as f:
                    self.telemetry_buffer = json.load(f)
                self.total_samples = len(self.telemetry_buffer)
                logger.info(f"Loaded {self.total_samples} telemetry samples from disk.")
            else:
                self.telemetry_buffer = []
        except Exception as e:
            logger.warning(f"Could not load buffer: {e}")
            self.telemetry_buffer = []

    def _save_buffer(self):
        """Persist the telemetry buffer to disk."""
        try:
            os.makedirs(os.path.dirname(BUFFER_PATH), exist_ok=True)
            # Only keep the last MAX_BUFFER_SIZE samples
            trimmed = self.telemetry_buffer[-MAX_BUFFER_SIZE:]
            with open(BUFFER_PATH, "w") as f:
                json.dump(trimmed, f)
        except Exception as e:
            logger.warning(f"Could not save buffer: {e}")

    def _load_stats(self):
        """Load stats about connected servers."""
        try:
            if os.path.exists(STATS_PATH):
                with open(STATS_PATH, "r") as f:
                    stats = json.load(f)
                self.connected_servers = set(stats.get("servers", []))
        except Exception:
            self.connected_servers = set()

    def _save_stats(self):
        """Save stats about connected servers."""
        try:
            os.makedirs(os.path.dirname(STATS_PATH), exist_ok=True)
            with open(STATS_PATH, "w") as f:
                json.dump({
                    "servers": list(self.connected_servers),
                    "total_samples": self.total_samples,
                    "last_train": time.strftime("%Y-%m-%d %H:%M:%S"),
                }, f, indent=2)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Training
    # ------------------------------------------------------------------
    def train_on_buffer(self):
        """Trains the global Isolation Forest on ALL accumulated telemetry."""
        with self._lock:
            n = len(self.telemetry_buffer)
            if n < MIN_TRAIN_SAMPLES:
                logger.warning(f"Only {n}/{MIN_TRAIN_SAMPLES} samples. Need more.")
                return

            logger.info(f"Training Global Isolation Forest on {n} samples "
                        f"from {len(self.connected_servers)} servers...")

            X = np.array(self.telemetry_buffer, dtype=np.float64)

            self.scaler = StandardScaler()
            X_scaled = self.scaler.fit_transform(X)

            self.model = IsolationForest(
                n_estimators=200,
                contamination=0.005,
                max_samples="auto",
                random_state=42,
                n_jobs=-1,
            )
            self.model.fit(X_scaled)

            self._save_model()
            self._save_stats()
            self.samples_since_last_train = 0

            # Trim buffer to prevent unbounded growth
            if len(self.telemetry_buffer) > MAX_BUFFER_SIZE:
                self.telemetry_buffer = self.telemetry_buffer[-MAX_BUFFER_SIZE:]

            self._save_buffer()
            logger.info(f"Global model trained. Servers contributing: "
                        f"{len(self.connected_servers)} | Samples: {n}")

    # ------------------------------------------------------------------
    # Feature Extraction
    # ------------------------------------------------------------------
    def extract_features(self, payload):
        """Converts JSON payload into a fixed-order numerical feature vector."""
        try:
            features = []
            for name in FEATURE_NAMES:
                val = payload.get(name, 0.0)
                features.append(float(val))
            return features
        except (ValueError, TypeError) as e:
            logger.warning(f"Feature extraction failed: {e}")
            return None

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------
    def analyze(self, player_id, telemetry_payload,
                is_training_mode=False, server_id=None):
        """
        Analyze a single telemetry frame.
        server_id tracks which FiveM server sent this data.
        """
        features = self.extract_features(telemetry_payload)
        if not features:
            return {"severity": "ERROR", "description": "Malformed telemetry data"}

        # Track which servers are contributing
        if server_id:
            self.connected_servers.add(server_id)

        self.total_samples += 1
        self.samples_since_last_train += 1

        # ---- Always add to global buffer (training data) ----
        self.telemetry_buffer.append(features)

        # ---- Auto-retrain check ----
        should_train = False
        if not self.model and len(self.telemetry_buffer) >= MIN_TRAIN_SAMPLES:
            should_train = True
        elif self.model and self.samples_since_last_train >= RETRAIN_INTERVAL:
            should_train = True

        if should_train:
            # Train in background thread so we don't block the API
            thread = threading.Thread(target=self.train_on_buffer)
            thread.start()

        # ---- Periodic buffer save (every 500 samples) ----
        if self.total_samples % 500 == 0:
            threading.Thread(target=self._save_buffer).start()

        # ---- Training mode without a model: just gather ----
        if not self.model:
            gathered = len(self.telemetry_buffer)
            servers = len(self.connected_servers)
            return {
                "severity": "SAFE",
                "description": (f"Global model gathering data "
                                f"({gathered} samples, {servers} servers)")
            }

        # ---- Live Inference (runs even in training mode so we can observe) ----
        try:
            X = np.array([features], dtype=np.float64)
            X_scaled = self.scaler.transform(X)

            prediction = self.model.predict(X_scaled)[0]
            score = self.model.decision_function(X_scaled)[0]

            if prediction == -1:
                reason = self._classify_anomaly(features)
                return {
                    "severity": "HIGH",
                    "description": f"[ML] {reason} (score: {score:.4f})"
                }

            return {
                "severity": "SAFE",
                "description": f"Normal (score: {score:.4f})"
            }

        except Exception as e:
            logger.error(f"Inference failed for player {player_id}: {e}")
            return {"severity": "ERROR", "description": str(e)}

    # ------------------------------------------------------------------
    def _classify_anomaly(self, features):
        """Heuristic classification of the anomaly type."""
        velocity       = features[0]
        z_delta        = features[1]
        teleport_dist  = features[2]
        heading_delta  = features[3]
        nearby_total   = features[11]
        events_per_sec = features[12]

        if teleport_dist > 100:
            return f"Teleportation ({teleport_dist:.0f}m jump)"
        if velocity > 80:
            return f"Speedhack ({velocity:.1f} m/s)"
        if z_delta > 15:
            return f"Flyhack / Noclip (Z+{z_delta:.1f}m)"
        if heading_delta > 120:
            return f"Aimbot / Snap ({heading_delta:.0f} deg in one frame)"
        if nearby_total > 30:
            return f"Entity Spawner ({nearby_total:.0f} entities nearby)"
        if events_per_sec > 20:
            return f"Event Executor ({events_per_sec:.0f} events/sec)"

        return "Behavioral Anomaly"

    # ------------------------------------------------------------------
    def get_stats(self):
        """Returns stats for the dashboard / monitoring."""
        return {
            "total_samples": self.total_samples,
            "buffer_size": len(self.telemetry_buffer),
            "connected_servers": len(self.connected_servers),
            "server_list": list(self.connected_servers),
            "model_loaded": self.model is not None,
            "samples_until_retrain": max(0, RETRAIN_INTERVAL - self.samples_since_last_train),
        }
