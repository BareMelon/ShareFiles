"""
Stockguard Vision AI — CPU-Only Screenshot Analysis.

Uses OpenCV classical computer vision to detect cheat overlays
in player screenshots. Triggered surgically when the behavioral
ML flags a player as suspicious.

Detection targets:
  - ESP Boxes (neon-colored perfect rectangles around entities)
  - Mod Menu overlays (semi-transparent panels with text)
  - Crosshair overlays (center-screen markers)
  - Abnormal HUD elements (health bars on other players)

Performance: ~15ms per frame on a modern CPU. 15 frames = ~200ms.
"""

import os
import io
import time
import base64
import logging
import numpy as np

try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False

logger = logging.getLogger("Vision_AI")

EVIDENCE_DIR = "evidence"


class ScreenshotAnalyzer:
    """
    CPU-only cheat overlay detection using OpenCV.
    No GPU or neural network required.
    """

    # HSV ranges for common cheat overlay colors
    # Cheats use neon colors that don't naturally appear in GTA V
    NEON_COLORS = {
        "neon_green":  {"lower": np.array([35, 150, 150]),  "upper": np.array([85, 255, 255])},
        "neon_red":    {"lower": np.array([0, 150, 150]),   "upper": np.array([10, 255, 255])},
        "neon_red2":   {"lower": np.array([170, 150, 150]), "upper": np.array([180, 255, 255])},
        "neon_cyan":   {"lower": np.array([80, 150, 150]),  "upper": np.array([100, 255, 255])},
        "neon_magenta":{"lower": np.array([140, 150, 150]), "upper": np.array([170, 255, 255])},
        "neon_yellow": {"lower": np.array([20, 150, 200]),  "upper": np.array([35, 255, 255])},
        "pure_white":  {"lower": np.array([0, 0, 240]),     "upper": np.array([180, 15, 255])},
    }

    # Minimum contour area to consider (filters noise)
    MIN_CONTOUR_AREA = 500
    # Maximum contour area (ignore full-screen detections)
    MAX_CONTOUR_AREA_RATIO = 0.3

    def __init__(self):
        if not CV2_AVAILABLE:
            logger.error("OpenCV not installed! Vision AI disabled. Install: pip install opencv-python-headless")
            return
        os.makedirs(EVIDENCE_DIR, exist_ok=True)
        logger.info("Vision AI initialized (CPU-only OpenCV).")

    def _decode_frame(self, b64_data):
        """Decode a base64 screenshot into an OpenCV image."""
        try:
            img_bytes = base64.b64decode(b64_data)
            img_array = np.frombuffer(img_bytes, dtype=np.uint8)
            img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
            return img
        except Exception as e:
            logger.warning(f"Failed to decode frame: {e}")
            return None

    def _detect_neon_rectangles(self, img):
        """
        Detect neon-colored rectangular outlines (ESP boxes).
        
        ESP cheats draw perfect rectangles in neon colors around
        players/entities. GTA V's organic world never produces
        geometrically perfect neon rectangles.
        """
        detections = []
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        img_area = img.shape[0] * img.shape[1]
        max_area = img_area * self.MAX_CONTOUR_AREA_RATIO

        for color_name, bounds in self.NEON_COLORS.items():
            # Create mask for this neon color
            mask = cv2.inRange(hsv, bounds["lower"], bounds["upper"])

            # Morphological operations to clean up noise
            kernel = np.ones((3, 3), np.uint8)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)

            # Find contours
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            for contour in contours:
                area = cv2.contourArea(contour)
                if area < self.MIN_CONTOUR_AREA or area > max_area:
                    continue

                # Approximate the contour to a polygon
                peri = cv2.arcLength(contour, True)
                approx = cv2.approxPolyDP(contour, 0.04 * peri, True)

                # ESP boxes are rectangles (4 vertices)
                if len(approx) == 4:
                    # Check if it's actually rectangular (not a random quad)
                    x, y, w, h = cv2.boundingRect(approx)
                    aspect_ratio = w / float(h) if h > 0 else 0
                    rect_area = w * h
                    fill_ratio = area / rect_area if rect_area > 0 else 0

                    # ESP boxes typically have aspect ratios between 0.3 and 3.0
                    # and are mostly outline (low fill ratio)
                    if 0.2 <= aspect_ratio <= 4.0 and fill_ratio < 0.6:
                        detections.append({
                            "type": "ESP_BOX",
                            "color": color_name,
                            "bbox": (x, y, w, h),
                            "confidence": min(1.0, fill_ratio * 2 + 0.3),
                        })

        return detections

    def _detect_crosshair(self, img):
        """
        Detect custom crosshair overlays at the center of the screen.
        
        Many cheats draw custom crosshairs. We look for small, bright,
        geometric shapes at the exact center of the frame.
        """
        detections = []
        h, w = img.shape[:2]
        center_x, center_y = w // 2, h // 2

        # Crop a small region around the center (60x60 pixels)
        crop_size = 30
        center_crop = img[
            max(0, center_y - crop_size):min(h, center_y + crop_size),
            max(0, center_x - crop_size):min(w, center_x + crop_size)
        ]

        if center_crop.size == 0:
            return detections

        # Convert to grayscale and threshold for bright pixels
        gray = cv2.cvtColor(center_crop, cv2.COLOR_BGR2GRAY)
        _, thresh = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY)

        # Count bright pixels in the center region
        bright_pixels = cv2.countNonZero(thresh)
        total_pixels = center_crop.shape[0] * center_crop.shape[1]

        # A crosshair typically covers 5-40% of the center crop
        bright_ratio = bright_pixels / total_pixels if total_pixels > 0 else 0

        if 0.03 <= bright_ratio <= 0.5:
            # Check for cross-shaped or dot-shaped patterns
            # using Hough line detection
            edges = cv2.Canny(center_crop, 50, 150)
            lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 10, minLineLength=5, maxLineGap=3)

            if lines is not None and len(lines) >= 2:
                detections.append({
                    "type": "CROSSHAIR",
                    "confidence": min(1.0, bright_ratio * 3),
                    "lines_detected": len(lines),
                })

        return detections

    def _detect_overlay_panel(self, img):
        """
        Detect semi-transparent menu overlays (mod menus).
        
        Mod menus typically appear as dark semi-transparent panels
        with bright text, usually on the left or right side of the screen.
        """
        detections = []
        h, w = img.shape[:2]

        # Check left third and right third of screen
        regions = {
            "left": img[:, :w // 3],
            "right": img[:, 2 * w // 3:],
        }

        for region_name, region in regions.items():
            if region.size == 0:
                continue

            gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)

            # Look for large dark semi-transparent areas
            _, dark_mask = cv2.threshold(gray, 60, 255, cv2.THRESH_BINARY_INV)

            # Find large dark contours (menu background panels)
            contours, _ = cv2.findContours(dark_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            for contour in contours:
                area = cv2.contourArea(contour)
                region_area = region.shape[0] * region.shape[1]

                # Menu panels are typically 10-60% of the side region
                if area > region_area * 0.1 and area < region_area * 0.7:
                    x, y, cw, ch = cv2.boundingRect(contour)
                    aspect = cw / float(ch) if ch > 0 else 0

                    # Menu panels are tall and narrow (aspect < 1.0)
                    if 0.1 <= aspect <= 1.5:
                        # Check if there's bright text inside the dark area
                        panel_crop = gray[y:y + ch, x:x + cw]
                        _, text_mask = cv2.threshold(panel_crop, 180, 255, cv2.THRESH_BINARY)
                        text_pixels = cv2.countNonZero(text_mask)
                        text_ratio = text_pixels / (cw * ch) if (cw * ch) > 0 else 0

                        # Menu panels have 5-30% bright text on dark background
                        if 0.03 <= text_ratio <= 0.4:
                            detections.append({
                                "type": "MENU_OVERLAY",
                                "region": region_name,
                                "confidence": min(1.0, text_ratio * 4),
                                "panel_size": (cw, ch),
                            })

        return detections

    def analyze_frame(self, b64_image):
        """Analyze a single screenshot frame for cheat overlays."""
        if not CV2_AVAILABLE:
            return {"detections": [], "error": "OpenCV not available"}

        img = self._decode_frame(b64_image)
        if img is None:
            return {"detections": [], "error": "Failed to decode image"}

        detections = []
        detections.extend(self._detect_neon_rectangles(img))
        detections.extend(self._detect_crosshair(img))
        detections.extend(self._detect_overlay_panel(img))

        return {"detections": detections, "error": None}

    def analyze_sequence(self, player_id, server_id, frames):
        """
        Analyze a sequence of 15 screenshots for cheat overlays.
        
        Decision logic:
          - If ESP boxes appear in 3+ frames → CRITICAL (instant ban)
          - If menu overlay in 2+ frames → CRITICAL
          - If crosshair in 5+ frames → HIGH (might be a normal overlay)
          - Otherwise → SAFE (feed back to ML as probably legit)
        """
        if not CV2_AVAILABLE:
            return {
                "severity": "ERROR",
                "description": "OpenCV not installed on server",
                "detections": [],
            }

        start_time = time.time()
        all_detections = []
        esp_count = 0
        menu_count = 0
        crosshair_count = 0

        for i, frame in enumerate(frames):
            result = self.analyze_frame(frame)
            frame_detections = result.get("detections", [])
            all_detections.extend(frame_detections)

            for det in frame_detections:
                if det["type"] == "ESP_BOX":
                    esp_count += 1
                elif det["type"] == "MENU_OVERLAY":
                    menu_count += 1
                elif det["type"] == "CROSSHAIR":
                    crosshair_count += 1

        elapsed = time.time() - start_time
        logger.info(f"Vision analysis for {player_id}: {len(frames)} frames "
                    f"in {elapsed:.2f}s | ESP={esp_count} MENU={menu_count} "
                    f"CROSS={crosshair_count}")

        # Decision logic
        severity = "SAFE"
        description = f"No cheat overlays detected ({len(frames)} frames analyzed)"

        if esp_count >= 3:
            severity = "CRITICAL"
            description = f"ESP Detected: {esp_count} rectangular overlays across {len(frames)} frames"
        elif menu_count >= 2:
            severity = "CRITICAL"
            description = f"Mod Menu Detected: {menu_count} panel overlays across {len(frames)} frames"
        elif crosshair_count >= 5:
            severity = "HIGH"
            description = f"Custom Crosshair: {crosshair_count} crosshair markers across {len(frames)} frames"
        elif esp_count >= 1 or menu_count >= 1:
            severity = "MEDIUM"
            description = f"Possible overlay: ESP={esp_count}, Menu={menu_count} (below threshold)"

        # Save evidence if critical
        evidence_path = None
        if severity in ("CRITICAL", "HIGH") and len(frames) > 0:
            evidence_path = self._save_evidence(player_id, server_id, frames, all_detections)

        return {
            "severity": severity,
            "description": description,
            "detections": all_detections,
            "evidence_path": evidence_path,
            "analysis_time_ms": round(elapsed * 1000),
            "frame_count": len(frames),
        }

    def _save_evidence(self, player_id, server_id, frames, detections):
        """Save flagged screenshots as evidence with detection annotations."""
        try:
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            evidence_dir = os.path.join(EVIDENCE_DIR, f"{player_id}_{timestamp}")
            os.makedirs(evidence_dir, exist_ok=True)

            # Save the first frame with annotations
            for i, frame_b64 in enumerate(frames[:5]):  # Save up to 5 frames
                img = self._decode_frame(frame_b64)
                if img is not None:
                    # Draw detection boxes on the image
                    for det in detections:
                        if det["type"] == "ESP_BOX" and "bbox" in det:
                            x, y, w, h = det["bbox"]
                            cv2.rectangle(img, (x, y), (x + w, y + h), (0, 0, 255), 2)
                            cv2.putText(img, f"ESP ({det['color']})",
                                        (x, y - 10), cv2.FONT_HERSHEY_SIMPLEX,
                                        0.5, (0, 0, 255), 1)

                    path = os.path.join(evidence_dir, f"frame_{i}.jpg")
                    cv2.imwrite(path, img)

            logger.info(f"Evidence saved: {evidence_dir}")
            return evidence_dir

        except Exception as e:
            logger.error(f"Failed to save evidence: {e}")
            return None
