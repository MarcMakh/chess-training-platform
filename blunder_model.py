"""
blunder_model.py — PyTorch model that predicts blunder probability
                   from a position feature vector.

Architecture: 3-layer MLP with residual skip + dropout.
Input  : 83-dim float32 feature vector (see engine.extract_features)
Output : scalar in [0, 1] — probability of a blunder on this position.

Training pipeline
-----------------
1. Annotate games with `classifier.annotate_game` → list[AnnotatedMove]
2. Call `build_dataset` to get (X, y) arrays.
3. Instantiate `BlunderPredictor` and call `.fit(X, y)`.
4. Save/load with `.save()` / `.load()`.
5. Call `.predict(board)` for live inference.
"""

from __future__ import annotations
import numpy as np
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import chess

# ------------------------------------------------------------------ #
#  Feature dim (must match engine.py)                                #
# ------------------------------------------------------------------ #
FEATURE_DIM = 83


# ------------------------------------------------------------------ #
#  Dataset builder                                                    #
# ------------------------------------------------------------------ #

def build_dataset(
    annotations_list: list,          # list of list[AnnotatedMove]
) -> tuple[np.ndarray, np.ndarray]:
    """
    Flatten a collection of annotated games into (X, y) arrays.

    X : (N, FEATURE_DIM) float32
    y : (N,)             float32  — 1.0 if blunder, 0.0 otherwise
    """
    from classifier import MoveQuality

    xs, ys = [], []
    for annotations in annotations_list:
        for ann in annotations:
            xs.append(ann.features)
            ys.append(1.0 if ann.quality == MoveQuality.BLUNDER else 0.0)
    return np.stack(xs).astype(np.float32), np.array(ys, dtype=np.float32)


# ------------------------------------------------------------------ #
#  Model definition                                                   #
# ------------------------------------------------------------------ #

try:
    import torch
    import torch.nn as nn
    import torch.optim as optim
    from torch.utils.data import DataLoader, TensorDataset
    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False


def _require_torch():
    if not TORCH_AVAILABLE:
        raise ImportError(
            "PyTorch is not installed. Run:\n"
            "  pip install torch\n"
            "then restart the interpreter."
        )


class _BlunderNet(nn.Module if TORCH_AVAILABLE else object):
    """
    3-layer MLP with residual connection.

    83 → 256 → 256 → 128 → 1
    Skip: 83 → (linear projection) → 128 before final layer.
    """

    def __init__(self, input_dim: int = FEATURE_DIM, dropout: float = 0.3):
        if not TORCH_AVAILABLE:
            raise ImportError("PyTorch not available.")
        super().__init__()
        self.fc1  = nn.Linear(input_dim, 256)
        self.fc2  = nn.Linear(256, 256)
        self.fc3  = nn.Linear(256, 128)
        self.skip = nn.Linear(input_dim, 128)
        self.out  = nn.Linear(128, 1)
        self.drop = nn.Dropout(dropout)
        self.bn1  = nn.BatchNorm1d(256)
        self.bn2  = nn.BatchNorm1d(256)
        self.bn3  = nn.BatchNorm1d(128)
        self.act  = nn.GELU()

    def forward(self, x):
        residual = self.skip(x)
        h = self.act(self.bn1(self.fc1(x)))
        h = self.drop(h)
        h = self.act(self.bn2(self.fc2(h)))
        h = self.drop(h)
        h = self.act(self.bn3(self.fc3(h)) + residual)
        return torch.sigmoid(self.out(h)).squeeze(-1)


# ------------------------------------------------------------------ #
#  High-level trainer / predictor                                     #
# ------------------------------------------------------------------ #

class BlunderPredictor:
    """
    Wraps _BlunderNet with sklearn-style fit/predict API.

    Example
    -------
    >>> predictor = BlunderPredictor()
    >>> predictor.fit(X_train, y_train, epochs=30)
    >>> prob = predictor.predict(board)
    >>> print(f"Blunder probability: {prob:.1%}")
    """

    def __init__(
        self,
        lr: float = 1e-3,
        batch_size: int = 512,
        pos_weight: float = 4.0,   # blunders are ~20% of moves → upweight
        device: str = "auto",
    ):
        _require_torch()
        if device == "auto":
            self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        else:
            self.device = torch.device(device)
        self.model = _BlunderNet().to(self.device)
        self.lr = lr
        self.batch_size = batch_size
        self.pos_weight = pos_weight
        self._trained = False

    # ---------------------------------------------------------------- #
    #  Training                                                          #
    # ---------------------------------------------------------------- #

    def fit(
        self,
        X: np.ndarray,
        y: np.ndarray,
        epochs: int = 50,
        val_split: float = 0.1,
        verbose: bool = True,
    ) -> dict:
        """
        Train on (X, y). Returns history dict with train/val loss per epoch.
        Uses BCEWithLogitsLoss with positive class weighting.
        """
        n_val = max(1, int(len(X) * val_split))
        idx = np.random.permutation(len(X))
        val_idx, train_idx = idx[:n_val], idx[n_val:]

        X_t = torch.tensor(X[train_idx]).to(self.device)
        y_t = torch.tensor(y[train_idx]).to(self.device)
        X_v = torch.tensor(X[val_idx]).to(self.device)
        y_v = torch.tensor(y[val_idx]).to(self.device)

        train_ds = TensorDataset(X_t, y_t)
        loader   = DataLoader(train_ds, batch_size=self.batch_size, shuffle=True)

        pw = torch.tensor([self.pos_weight], device=self.device)
        criterion = nn.BCELoss()           # model already applies sigmoid
        optimizer = optim.AdamW(self.model.parameters(), lr=self.lr, weight_decay=1e-4)
        scheduler = optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

        history = {"train_loss": [], "val_loss": [], "val_auc": []}

        for epoch in range(1, epochs + 1):
            self.model.train()
            total_loss = 0.0
            for xb, yb in loader:
                optimizer.zero_grad()
                pred = self.model(xb)
                # Manual pos_weight inside BCE
                weights = torch.where(yb == 1, pw.expand_as(yb), torch.ones_like(yb))
                loss = (weights * nn.functional.binary_cross_entropy(pred, yb, reduction="none")).mean()
                loss.backward()
                nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                optimizer.step()
                total_loss += loss.item() * len(xb)
            scheduler.step()

            avg_train_loss = total_loss / len(train_idx)

            # Validation
            self.model.eval()
            with torch.no_grad():
                val_pred = self.model(X_v)
                val_loss = nn.functional.binary_cross_entropy(val_pred, y_v).item()
                val_auc  = _roc_auc_numpy(y_v.cpu().numpy(), val_pred.cpu().numpy())

            history["train_loss"].append(avg_train_loss)
            history["val_loss"].append(val_loss)
            history["val_auc"].append(val_auc)

            if verbose and (epoch % 5 == 0 or epoch == 1):
                print(
                    f"  Epoch {epoch:>3}/{epochs}  "
                    f"train_loss={avg_train_loss:.4f}  "
                    f"val_loss={val_loss:.4f}  "
                    f"val_AUC={val_auc:.4f}"
                )

        self._trained = True
        return history

    # ---------------------------------------------------------------- #
    #  Inference                                                         #
    # ---------------------------------------------------------------- #

    def predict_features(self, features: np.ndarray) -> float:
        """Return blunder probability for a pre-computed feature vector."""
        _require_torch()
        self.model.eval()
        with torch.no_grad():
            x = torch.tensor(features[None], device=self.device)
            return float(self.model(x).item())

    def predict(self, board: chess.Board) -> float:  # type: ignore[name-defined]
        """Return blunder probability for a live chess.Board position."""
        from engine import extract_features
        return self.predict_features(extract_features(board))

    # ---------------------------------------------------------------- #
    #  Persistence                                                       #
    # ---------------------------------------------------------------- #

    def save(self, path: str | Path = "blunder_model.pt"):
        _require_torch()
        torch.save(self.model.state_dict(), path)
        print(f"Model saved → {path}")

    def load(self, path: str | Path = "blunder_model.pt"):
        _require_torch()
        self.model.load_state_dict(torch.load(path, map_location=self.device))
        self._trained = True
        print(f"Model loaded ← {path}")

    # ---------------------------------------------------------------- #
    #  Calibration helper                                                #
    # ---------------------------------------------------------------- #

    def threshold_metrics(self, X: np.ndarray, y: np.ndarray, threshold: float = 0.4) -> dict:
        """Precision / recall / F1 at a given probability threshold."""
        _require_torch()
        self.model.eval()
        with torch.no_grad():
            probs = self.model(torch.tensor(X, device=self.device)).cpu().numpy()
        preds = (probs >= threshold).astype(int)
        tp = int(((preds == 1) & (y == 1)).sum())
        fp = int(((preds == 1) & (y == 0)).sum())
        fn = int(((preds == 0) & (y == 1)).sum())
        precision = tp / (tp + fp + 1e-9)
        recall    = tp / (tp + fn + 1e-9)
        f1        = 2 * precision * recall / (precision + recall + 1e-9)
        return {"precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "fn": fn}


# ------------------------------------------------------------------ #
#  Utility: fast numpy ROC-AUC                                        #
# ------------------------------------------------------------------ #

def _roc_auc_numpy(y_true: np.ndarray, y_score: np.ndarray) -> float:
    """Simple trapezoidal AUC, avoids sklearn dependency."""
    if len(np.unique(y_true)) < 2:
        return 0.5
    desc_score_indices = np.argsort(-y_score)
    y_true_sorted = y_true[desc_score_indices]
    tp = np.cumsum(y_true_sorted)
    fp = np.cumsum(1 - y_true_sorted)
    tp_rate = tp / (tp[-1] + 1e-9)
    fp_rate = fp / (fp[-1] + 1e-9)
    return float(np.trapz(tp_rate, fp_rate))
