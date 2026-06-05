"""
engine.py — Multi-engine support: Stockfish + Leela Chess Zero (Lc0).

Environment variables (optional — falls back to PATH):
    STOCKFISH_PATH   e.g. C:/engines/stockfish/stockfish.exe
    LC0_PATH         e.g. C:/engines/lc0/lc0.exe
    LC0_WEIGHTS      path to weights file (Lc0 auto-detects if omitted)

Usage:
    with EnginePool.stockfish() as eng:
        result = eng.analyse(board)

    with EnginePool.lc0() as eng:         # GPU-accelerated on RTX 5070 Ti
        result = eng.analyse(board)

    with EnginePool.best() as eng:        # auto-picks best available
        result = eng.analyse(board)
"""

import os
import chess
import chess.engine
import chess.pgn
import numpy as np
import subprocess
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum


STOCKFISH_PATH = os.environ.get("STOCKFISH_PATH", "stockfish")
LC0_PATH       = os.environ.get("LC0_PATH",       "lc0")
LC0_WEIGHTS    = os.environ.get("LC0_WEIGHTS",    "")


class EngineType(str, Enum):
    STOCKFISH = "stockfish"
    LC0       = "lc0"


# ── Shared result type ───────────────────────────────────────────────

@dataclass
class PositionEval:
    fen: str
    score_cp: Optional[int]
    mate_in: Optional[int]
    best_move: Optional[str]
    depth: int
    engine: EngineType = EngineType.STOCKFISH
    pv: list = field(default_factory=list)

    @property
    def score_float(self) -> float:
        if self.mate_in is not None:
            return 999.0 if self.mate_in > 0 else -999.0
        return (self.score_cp or 0) / 100.0

    def __repr__(self):
        score = f"M{self.mate_in}" if self.mate_in else f"{self.score_float:+.2f}"
        return f"<PositionEval [{self.engine.value}] score={score} best={self.best_move} depth={self.depth}>"


# ── Base engine class ────────────────────────────────────────────────

class BaseEngine:
    engine_type: EngineType = EngineType.STOCKFISH

    def __init__(self):
        self._engine: Optional[chess.engine.SimpleEngine] = None

    def open(self):
        raise NotImplementedError

    def close(self):
        if self._engine:
            try:
                self._engine.quit()
            except Exception:
                pass
            self._engine = None

    def __enter__(self):
        return self.open()

    def __exit__(self, *_):
        self.close()

    def _parse_info(self, board: chess.Board, info: dict) -> PositionEval:
        score = info["score"].white()
        cp    = score.score(mate_score=None)
        mate  = score.mate()
        pv    = [m.uci() for m in info.get("pv", [])]
        best  = pv[0] if pv else None
        return PositionEval(
            fen=board.fen(), score_cp=cp, mate_in=mate,
            best_move=best, depth=info.get("depth", 0),
            engine=self.engine_type, pv=pv,
        )

    def analyse(self, board: chess.Board, depth: int = 20, multipv: int = 1) -> list:
        assert self._engine, "Engine not open."
        info_list = self._engine.analyse(
            board, chess.engine.Limit(depth=depth), multipv=multipv
        )
        if isinstance(info_list, dict):
            info_list = [info_list]
        return [self._parse_info(board, i) for i in info_list]

    def best_move(self, board: chess.Board, time_limit: float = 0.5) -> Optional[chess.Move]:
        assert self._engine, "Engine not open."
        result = self._engine.play(board, chess.engine.Limit(time=time_limit))
        return result.move


# ── Stockfish ────────────────────────────────────────────────────────

class StockfishEngine(BaseEngine):
    """
    Stockfish — best for: blunder detection, opening analysis, endgame,
    training data generation. Fast CPU engine.

    Strengths  : Extremely fast, precise centipawn evals, tablebase support
    Weaknesses : Plays "computer moves" that look odd to humans
    Best for   : Your classifier, blunder model training, analysis
    """
    engine_type = EngineType.STOCKFISH

    def __init__(self, path: str = STOCKFISH_PATH, threads: int = 2, hash_mb: int = 128):
        super().__init__()
        self.path    = path
        self.options = {"Threads": threads, "Hash": hash_mb}

    def open(self):
        self._engine = chess.engine.SimpleEngine.popen_uci(self.path)
        self._engine.configure(self.options)
        return self

    @staticmethod
    def is_available(path: str = STOCKFISH_PATH) -> bool:
        try:
            e = chess.engine.SimpleEngine.popen_uci(path)
            e.quit()
            return True
        except Exception:
            return False


# ── Leela Chess Zero ─────────────────────────────────────────────────

class Lc0Engine(BaseEngine):
    """
    Leela Chess Zero — best for: strategic/positional understanding,
    opening theory, natural instructive play. GPU-accelerated.

    Strengths  : Plays human-like moves, great at imbalances & compensation,
                 brilliant for understanding WHY a position is better
    Weaknesses : Slow on CPU, needs a GPU (RTX 5070 Ti = excellent)
    Best for   : Repertoire drilling, position explanations, strategic coaching

    GPU note   : With an RTX 5070 Ti, Lc0 will run ~100× faster than CPU.
                 Download the CUDA backend from https://lczero.org/play/download/
    """
    engine_type = EngineType.LC0

    # Recommended weights — the strongest freely available network
    RECOMMENDED_WEIGHTS_URL = "https://storage.lczero.org/files/networks-contrib/maia-1900.pb.gz"
    # Maia-1900 is trained to play like a 1900 Elo human — great for learning.
    # For pure strength, use the latest T80/T82 network from lczero.org.

    def __init__(
        self,
        path: str = LC0_PATH,
        weights: str = LC0_WEIGHTS,
        threads: int = 2,
        backend: str = "auto",    # "cuda", "opencl", "blas", "auto"
        nodes: int = 800,         # MCTS nodes per move (higher = stronger/slower)
    ):
        super().__init__()
        self.path    = path
        self.weights = weights
        self.threads = threads
        self.backend = backend
        self.nodes   = nodes

    def open(self):
        cmd = [self.path]
        self._engine = chess.engine.SimpleEngine.popen_uci(cmd)

        options = {"Threads": self.threads}
        if self.weights:
            options["WeightsFile"] = self.weights
        if self.backend != "auto":
            options["Backend"] = self.backend

        try:
            self._engine.configure(options)
        except chess.engine.EngineError:
            # Some options may not be supported — continue anyway
            pass
        return self

    def analyse(self, board: chess.Board, depth: int = 20, multipv: int = 1) -> list:
        """
        Lc0 uses MCTS nodes, not depth. We map depth→nodes heuristically.
        depth 10 → 200 nodes, depth 20 → 800, depth 30 → 3200.
        """
        assert self._engine, "Engine not open."
        nodes = min(self.nodes, 200 * (2 ** ((depth - 10) // 5)))
        nodes = max(100, nodes)
        info_list = self._engine.analyse(
            board, chess.engine.Limit(nodes=nodes), multipv=multipv
        )
        if isinstance(info_list, dict):
            info_list = [info_list]
        return [self._parse_info(board, i) for i in info_list]

    @staticmethod
    def is_available(path: str = LC0_PATH) -> bool:
        try:
            e = chess.engine.SimpleEngine.popen_uci(path)
            e.quit()
            return True
        except Exception:
            return False


# ── Engine pool / factory ────────────────────────────────────────────

class EnginePool:
    """
    Factory that returns the right engine for each task.

    Recommended pairing:
        Stockfish  → analysis, training data, blunder model
        Lc0        → strategic coaching, opening explanations, drilling
    """

    @staticmethod
    def stockfish(**kwargs) -> StockfishEngine:
        return StockfishEngine(**kwargs)

    @staticmethod
    def lc0(**kwargs) -> Lc0Engine:
        return Lc0Engine(**kwargs)

    @staticmethod
    def best(**kwargs) -> BaseEngine:
        """Return Stockfish if available, else Lc0, else raise."""
        if StockfishEngine.is_available():
            return StockfishEngine(**kwargs)
        if Lc0Engine.is_available():
            return Lc0Engine(**kwargs)
        raise RuntimeError(
            "No chess engine found.\n"
            "Install Stockfish: https://stockfishchess.org/download/\n"
            "Install Lc0:       https://lczero.org/play/download/"
        )

    @staticmethod
    def available_engines() -> dict:
        return {
            EngineType.STOCKFISH: StockfishEngine.is_available(),
            EngineType.LC0:       Lc0Engine.is_available(),
        }


# ── Position feature extractor ───────────────────────────────────────

PIECE_VALUES = {
    chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
    chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0,
}


def extract_features(board: chess.Board) -> np.ndarray:
    """83-dim float32 feature vector (see README for breakdown)."""
    feats: list = []
    stm = 1.0 if board.turn == chess.WHITE else -1.0
    feats.append(stm)

    mat_white, mat_black = 0.0, 0.0
    for colour in (chess.WHITE, chess.BLACK):
        for ptype in (chess.PAWN, chess.KNIGHT, chess.BISHOP,
                      chess.ROOK, chess.QUEEN, chess.KING):
            cnt = len(board.pieces(ptype, colour))
            feats.append(float(cnt))
            val = PIECE_VALUES[ptype] * cnt
            if colour == chess.WHITE:
                mat_white += val
            else:
                mat_black += val

    feats.append(mat_white - mat_black)
    feats.append(float(board.legal_moves.count()))

    board.push(chess.Move.null())
    feats.append(float(board.legal_moves.count()))
    board.pop()

    feats.append(float(board.is_check()))
    feats.append(float(board.has_kingside_castling_rights(board.turn)))
    feats.append(float(board.has_queenside_castling_rights(board.turn)))

    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if piece is None:
            feats.append(0.0)
        else:
            sign = 1 if piece.color == chess.WHITE else -1
            feats.append(float(sign * piece.piece_type))

    return np.array(feats, dtype=np.float32)


FEATURE_DIM = 83
