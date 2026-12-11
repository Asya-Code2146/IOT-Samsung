from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split


def generate_dataset(n_samples: int = 2400, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    distances = rng.uniform(5.0, 220.0, size=n_samples)
    person_detected = rng.integers(0, 2, size=n_samples)
    confidences = np.where(
        person_detected == 1,
        rng.uniform(0.50, 0.98, size=n_samples),
        rng.uniform(0.0, 0.45, size=n_samples),
    )

    labels = []
    for dist, person, conf in zip(distances, person_detected, confidences):
        if dist <= 50.0 or (dist <= 65.0 and person == 1 and conf >= 0.70):
            labels.append("BAHAYA")
        elif dist < 120.0:
            labels.append("WASPADA")
        else:
            labels.append("AMAN")

    return pd.DataFrame(
        {
            "distance_cm": np.round(distances, 2),
            "person_detected": person_detected,
            "confidence": np.round(confidences, 3),
            "label": labels,
        }
    )


def main() -> None:
    df = generate_dataset()
    X = df[["distance_cm", "person_detected", "confidence"]]
    y = df["label"]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    model = RandomForestClassifier(
        n_estimators=100,
        max_depth=8,
        random_state=42,
    )
    model.fit(X_train, y_train)

    preds = model.predict(X_test)
    acc = accuracy_score(y_test, preds)

    out_path = Path(__file__).resolve().parent / "model_risiko.joblib"
    joblib.dump(model, out_path)
    print(f"Model tersimpan di: {out_path} | Akurasi uji: {acc * 100:.2f}%")


if __name__ == "__main__":
    main()
