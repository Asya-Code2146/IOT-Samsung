from dataclasses import dataclass
from pathlib import Path
from typing import List
import io
import zipfile

import cv2
import numpy as np
import requests

import config

try:
    from ai_edge_litert.interpreter import Interpreter
    TFLITE_BACKEND = "ai-edge-litert"
except ImportError:
    try:
        from tflite_runtime.interpreter import Interpreter
        TFLITE_BACKEND = "tflite-runtime"
    except ImportError:
        import tensorflow as tf
        Interpreter = tf.lite.Interpreter
        TFLITE_BACKEND = "tensorflow.lite"


@dataclass
class Detection:
    label: str
    confidence: float
    box: tuple


def ensure_model_files(model_path: Path, labels_path: Path) -> None:
    if model_path.exists() and labels_path.exists():
        return

    if not config.AUTO_DOWNLOAD_MODEL:
        raise FileNotFoundError(
            f"Model atau label tidak ditemukan: {model_path} / {labels_path}"
        )

    model_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"[AI] Mengunduh model ringan TensorFlow Lite dari:\n     {config.DEFAULT_MODEL_URL}")
    resp = requests.get(config.DEFAULT_MODEL_URL, timeout=60)
    resp.raise_for_status()

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        for member in zf.namelist():
            filename = Path(member).name
            if filename.endswith(".tflite"):
                model_path.write_bytes(zf.read(member))
            elif filename.endswith(".txt"):
                labels_path.write_bytes(zf.read(member))

    if not model_path.exists() or not labels_path.exists():
        raise RuntimeError("Gagal mengekstrak file model .tflite atau labelmap.txt dari arsip ZIP.")
    print(f"[AI] Model berhasil disimpan di {model_path}")


def load_labels(labels_path: Path) -> List[str]:
    lines = [
        line.strip()
        for line in labels_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if lines and lines[0] == "???":
        lines = lines[1:]
    return lines


class TFLiteObjectDetector:
    def __init__(
        self,
        model_path: Path = config.MODEL_PATH,
        labels_path: Path = config.LABELS_PATH,
        confidence_threshold: float = config.CONFIDENCE_THRESHOLD,
        num_threads: int = config.NUM_THREADS,
    ) -> None:
        ensure_model_files(model_path, labels_path)
        self.labels = load_labels(labels_path)
        self.confidence_threshold = confidence_threshold

        self.interpreter = Interpreter(
            model_path=str(model_path),
            num_threads=num_threads,
        )
        self.interpreter.allocate_tensors()

        self.input_details = self.interpreter.get_input_details()
        self.output_details = self.interpreter.get_output_details()

        input_shape = self.input_details[0]["shape"]
        self.input_height = int(input_shape[1])
        self.input_width = int(input_shape[2])
        self.is_float_model = self.input_details[0]["dtype"] == np.float32

        self._idx_boxes = 0
        self._idx_classes = 1
        self._idx_scores = 2
        for i, detail in enumerate(self.output_details):
            shape = detail["shape"]
            if len(shape) == 3 and shape[-1] == 4:
                self._idx_boxes = i
            elif "score" in detail.get("name", "").lower():
                self._idx_scores = i
            elif "class" in detail.get("name", "").lower() or "category" in detail.get("name", "").lower():
                self._idx_classes = i

        print(
            f"[AI] Detector siap ({TFLITE_BACKEND}) | "
            f"Input: {self.input_width}x{self.input_height} | "
            f"Float: {self.is_float_model} | Kelas: {len(self.labels)}"
        )

    def detect(self, frame_bgr: np.ndarray) -> List[Detection]:
        frame_h, frame_w = frame_bgr.shape[:2]

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (self.input_width, self.input_height))
        input_data = np.expand_dims(resized, axis=0)

        if self.is_float_model:
            input_data = (np.float32(input_data) - 127.5) / 127.5
        else:
            input_data = np.uint8(input_data)

        self.interpreter.set_tensor(self.input_details[0]["index"], input_data)
        self.interpreter.invoke()

        boxes = self.interpreter.get_tensor(self.output_details[self._idx_boxes]["index"])[0]
        classes = self.interpreter.get_tensor(self.output_details[self._idx_classes]["index"])[0]
        scores = self.interpreter.get_tensor(self.output_details[self._idx_scores]["index"])[0]

        results: List[Detection] = []
        for i, score in enumerate(scores):
            if float(score) < self.confidence_threshold:
                continue

            class_id = int(classes[i])
            label = (
                self.labels[class_id]
                if 0 <= class_id < len(self.labels)
                else f"class_{class_id}"
            )

            ymin, xmin, ymax, xmax = boxes[i]
            x1 = max(0, int(xmin * frame_w))
            y1 = max(0, int(ymin * frame_h))
            x2 = min(frame_w, int(xmax * frame_w))
            y2 = min(frame_h, int(ymax * frame_h))

            results.append(Detection(label=label, confidence=float(score), box=(x1, y1, x2, y2)))

        results.sort(key=lambda d: d.confidence, reverse=True)
        return results

    @staticmethod
    def draw_detections(frame_bgr: np.ndarray, detections: List[Detection]) -> np.ndarray:
        for det in detections:
            x1, y1, x2, y2 = det.box
            is_target = (
                len(config.TARGET_OBJECTS) == 0
                or det.label.lower() in config.TARGET_OBJECTS
            )
            color = (0, 220, 0) if is_target else (0, 200, 255)

            cv2.rectangle(frame_bgr, (x1, y1), (x2, y2), color, 2)
            text = f"{det.label}: {det.confidence * 100:.1f}%"
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
            label_y = max(y1, th + 10)
            cv2.rectangle(frame_bgr, (x1, label_y - th - 10), (x1 + tw + 8, label_y), color, -1)
            cv2.putText(
                frame_bgr,
                text,
                (x1 + 4, label_y - 5),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (0, 0, 0),
                2,
            )
        return frame_bgr
