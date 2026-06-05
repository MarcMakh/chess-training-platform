"""
classifier.py — Mistake classifier: labels each move in a game.

Categories
----------
BRILLIANT  : engine 2nd+ choice but objectively strong (rare, heuristic)
BEST       : matches engine top choice
GOOD       : within 0.25 pawns of best
INACCURACY : 0.25 – 0.50 pawn loss
MISTAKE    : 0.50 – 1.50 pawn loss
BLUNDER    : > 1.50 pawn loss (or drops/misses a mate)
"""

from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from typing import Optional
import chess
import chess.pgn

from engine import StockfishEngine, PositionEval, extract_features
import numpy as np


class MoveQuality(str, Enum):
    BRILLIANT  = "brilliant"
    BEST       = "best"
    GOOD       = "good"
    INACCURACY = "inaccuracy"
    MISTAKE    = "mistake"
    BLUNDER    = "blunder"


@dataclass
class AnnotatedMove:
    move_number: int
    colour: str           # "white" / "black"
    move_uci: str
    move_san: str
    eval_before: PositionEval
    eval_after: PositionEval
    quality: MoveQuality
    centipawn_loss: float
    features: np.ndarray  # extracted BEFORE the move

    def __repr__(self):
        return (
            f"<AnnotatedMove #{self.move_number} {self.colour} {self.move_san} "
            f"[{self.quality.value}] cpl={self.centipawn_loss:.0f}>"
        )


def _cpl(eval_before: PositionEval, eval_after: PositionEval, colour: chess.Color) -> float:
    """
    Centipawn loss from the perspective of the side that just moved.
    Positive = loss, negative = gain (e.g. opponent blundered into us).
    """
    sign = 1.0 if colour == chess.WHITE else -1.0
    before = sign * eval_before.score_float * 100
    after  = sign * eval_after.score_float  * 100
    return before - after   # positive means score went down for mover


def classify_move(cpl: float, is_blunder_mate: bool) -> MoveQuality:
    if is_blunder_mate:
        return MoveQuality.BLUNDER
    if cpl <= 0:
        return MoveQuality.BEST       # score improved or held
    if cpl < 25:
        return MoveQuality.GOOD
    if cpl < 50:
        return MoveQuality.INACCURACY
    if cpl < 150:
        return MoveQuality.MISTAKE
    return MoveQuality.BLUNDER


def annotate_game(
    game: chess.pgn.Game,
    engine: StockfishEngine,
    depth: int = 18,
) -> list[AnnotatedMove]:
    """
    Walk through every move of a PGN game and classify each one.
    Returns a list of AnnotatedMove objects.
    """
    board = game.board()
    annotations: list[AnnotatedMove] = []
    node = game

    while node.variations:
        next_node = node.variations[0]
        move = next_node.move

        # Evaluate BEFORE
        evals_before = engine.analyse(board, depth=depth, multipv=1)
        eval_before = evals_before[0]
        features = extract_features(board)

        colour = board.turn
        move_number = board.fullmove_number
        move_san = board.san(move)
        move_uci = move.uci()

        # Make the move
        board.push(move)

        # Evaluate AFTER (from same white perspective)
        evals_after = engine.analyse(board, depth=depth, multipv=1)
        eval_after = evals_after[0]

        # Compute CPL
        cpl = _cpl(eval_before, eval_after, colour)

        # Detect blunder-into/out-of mate
        missed_mate = (
            eval_before.mate_in is not None
            and eval_before.mate_in > 0
            and eval_after.mate_in is None
        )
        is_blunder_mate = missed_mate or (cpl > 200 and eval_after.mate_in is not None
                                          and eval_after.mate_in < 0)

        quality = classify_move(cpl, is_blunder_mate)

        annotations.append(AnnotatedMove(
            move_number=move_number,
            colour="white" if colour == chess.WHITE else "black",
            move_uci=move_uci,
            move_san=move_san,
            eval_before=eval_before,
            eval_after=eval_after,
            quality=quality,
            centipawn_loss=max(0.0, cpl),
            features=features,
        ))

        node = next_node

    return annotations


def summarise(annotations: list[AnnotatedMove]) -> dict:
    """Return per-colour accuracy statistics."""
    result: dict = {"white": {}, "black": {}}
    for side in ("white", "black"):
        moves = [a for a in annotations if a.colour == side]
        if not moves:
            continue
        counts = {q: 0 for q in MoveQuality}
        for a in moves:
            counts[a.quality] += 1
        avg_cpl = np.mean([a.centipawn_loss for a in moves])
        # Accuracy formula inspired by Lichess
        accuracy = max(0, 103.1668 * np.exp(-0.04354 * avg_cpl) - 3.1669)
        result[side] = {
            "moves": len(moves),
            "avg_cpl": round(float(avg_cpl), 1),
            "accuracy_pct": round(float(accuracy), 1),
            "counts": {q.value: counts[q] for q in MoveQuality},
        }
    return result
