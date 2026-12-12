"""Local portrait geometry using OpenCV's bundled YuNet model."""

from pathlib import Path


def detect(data: bytes) -> dict:
    import cv2
    import numpy as np

    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Invalid portrait image")
    height, width = image.shape[:2]
    scale = min(1, 640 / max(width, height))
    sample = cv2.resize(image, (int(width * scale), int(height * scale)))
    h, w = sample.shape[:2]
    detector = cv2.FaceDetectorYN.create(
        str(Path(__file__).with_name("face_detection_yunet_2023mar.onnx")),
        "",
        (w, h),
        0.75,
        0.3,
        5000,
    )
    _, faces = detector.detect(sample)
    # Expand face boxes to include hair, hats, ears and chin, then preserve their union.
    regions = []
    for face in faces if faces is not None else []:
        x, y, fw, fh = (float(v) for v in face[:4])
        regions.append(
            (
                max(0, (x - fw * 0.25) / w),
                max(0, (y - fh * 0.6) / h),
                min(1, (x + fw * 1.25) / w),
                min(1, (y + fh * 1.2) / h),
            )
        )
    region = [0.0, 0.0, 1.0, 1.0]
    if regions:
        region = [
            min(r[0] for r in regions),
            min(r[1] for r in regions),
            max(r[2] for r in regions),
            max(r[3] for r in regions),
        ]
    return {"aspect": width / height, "region": region, "faces": len(regions)}
