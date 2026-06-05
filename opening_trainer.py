"""
opening_trainer.py — Interactive opening repertoire trainer.

Loads an ECO opening book (bundled with python-chess) and lets you
drill lines as either White or Black.  Also supports custom PGN repertoire files.

Usage (programmatic):
    trainer = OpeningTrainer(colour=chess.WHITE)
    trainer.load_pgn_repertoire("my_repertoire.pgn")
    trainer.start_drill()          # interactive CLI drill
"""

from __future__ import annotations
import random
import chess
import chess.pgn
import chess.polyglot
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class RepertoireLine:
    name: str
    moves: list[str]   # UCI move strings
    eco: str = ""
    pgn: str = ""


@dataclass
class DrillSession:
    colour: chess.Color
    lines_seen: int = 0
    correct: int = 0
    incorrect: int = 0
    mistakes: list[dict] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        total = self.correct + self.incorrect
        return 100.0 * self.correct / total if total else 0.0


class OpeningTrainer:
    """
    Loads opening lines and runs interactive drills.
    """

    # ------------------------------------------------------------------ #
    #  Built-in mini ECO book (pure python — no external file needed)     #
    # ------------------------------------------------------------------ #
    BUILTIN_OPENINGS: list[dict] = [
        {"name": "Ruy López (Spanish)",  "eco": "C60",
         "moves": ["e2e4","e7e5","g1f3","b8c6","f1b5"]},
        {"name": "Italian Game",          "eco": "C50",
         "moves": ["e2e4","e7e5","g1f3","b8c6","f1c4"]},
        {"name": "Sicilian Defense",      "eco": "B20",
         "moves": ["e2e4","c7c5"]},
        {"name": "Sicilian Najdorf",      "eco": "B90",
         "moves": ["e2e4","c7c5","g1f3","d7d6","d2d4","c5d4","f3d4","g8f6","b1c3","a7a6"]},
        {"name": "French Defense",        "eco": "C00",
         "moves": ["e2e4","e7e6","d2d4","d7d5"]},
        {"name": "Caro-Kann Defense",     "eco": "B10",
         "moves": ["e2e4","c7c6","d2d4","d7d5"]},
        {"name": "Queen's Gambit",        "eco": "D06",
         "moves": ["d2d4","d7d5","c2c4"]},
        {"name": "Queen's Gambit Accepted","eco": "D20",
         "moves": ["d2d4","d7d5","c2c4","d5c4"]},
        {"name": "Queen's Gambit Declined","eco": "D30",
         "moves": ["d2d4","d7d5","c2c4","e7e6"]},
        {"name": "King's Indian Defense", "eco": "E60",
         "moves": ["d2d4","g8f6","c2c4","g7g6","b1c3","f8g7","e2e4","d7d6"]},
        {"name": "Nimzo-Indian Defense",  "eco": "E20",
         "moves": ["d2d4","g8f6","c2c4","e7e6","b1c3","f8b4"]},
        {"name": "English Opening",       "eco": "A10",
         "moves": ["c2c4"]},
        {"name": "King's Gambit",         "eco": "C30",
         "moves": ["e2e4","e7e5","f2f4"]},
        {"name": "Pirc Defense",          "eco": "B07",
         "moves": ["e2e4","d7d6","d2d4","g8f6","b1c3","g7g6"]},
        {"name": "Dutch Defense",         "eco": "A80",
         "moves": ["d2d4","f7f5"]},
    ]

    def __init__(self, colour: chess.Color = chess.WHITE):
        self.colour = colour
        self.lines: list[RepertoireLine] = []
        self._load_builtin()

    # ------------------------------------------------------------------ #
    #  Loading                                                             #
    # ------------------------------------------------------------------ #

    def _load_builtin(self):
        for entry in self.BUILTIN_OPENINGS:
            self.lines.append(RepertoireLine(
                name=entry["name"],
                eco=entry["eco"],
                moves=entry["moves"],
            ))

    def load_pgn_repertoire(self, path: str | Path):
        """Parse a PGN file and add every game as a RepertoireLine."""
        path = Path(path)
        with open(path) as f:
            content = f.read()
        pgn_io = io.StringIO(content)
        while True:
            game = chess.pgn.read_game(pgn_io)
            if game is None:
                break
            name = game.headers.get("White", "?") + " vs " + game.headers.get("Black", "?")
            eco  = game.headers.get("ECO", "")
            moves = []
            board = game.board()
            for move in game.mainline_moves():
                moves.append(move.uci())
                board.push(move)
            self.lines.append(RepertoireLine(name=name, moves=moves, eco=eco))
        print(f"Loaded {len(self.lines)} lines from {path.name}")

    # ------------------------------------------------------------------ #
    #  Drill engine                                                        #
    # ------------------------------------------------------------------ #

    def _filter_lines(self) -> list[RepertoireLine]:
        """Return lines that are playable for the chosen colour."""
        filtered = []
        for line in self.lines:
            board = chess.Board()
            # Check if the chosen colour is actually the one to move at some point
            for i, uci in enumerate(line.moves):
                if board.turn == self.colour and i > 0:
                    filtered.append(line)
                    break
                try:
                    board.push_uci(uci)
                except Exception:
                    break
            else:
                # If line is only opponent moves, skip
                pass
        return filtered if filtered else self.lines  # fallback to all

    def quiz_line(self, line: RepertoireLine, session: DrillSession) -> bool:
        """
        Interactive single-line drill.
        Returns True if user got through the whole line correctly.
        """
        board = chess.Board()
        print(f"\n{'='*55}")
        print(f"  Opening: {line.name}  [{line.eco}]")
        print(f"  You are: {'White' if self.colour == chess.WHITE else 'Black'}")
        print(f"{'='*55}")

        for i, uci in enumerate(line.moves):
            move = chess.Move.from_uci(uci)

            if board.turn == self.colour:
                # User's turn — ask for input
                print(f"\nPosition after move {board.fullmove_number}:")
                print(board)
                user_input = input(
                    f"  Your move ({'w' if self.colour == chess.WHITE else 'b'}) > "
                ).strip().lower()

                # Accept both UCI and SAN
                try:
                    user_move = board.parse_san(user_input) if len(user_input) < 5 else chess.Move.from_uci(user_input)
                except Exception:
                    print("  ✗ Invalid move format.")
                    session.incorrect += 1
                    session.mistakes.append({"line": line.name, "expected": board.san(move), "got": user_input})
                    return False

                if user_move == move:
                    print(f"  ✓ Correct! ({board.san(move)})")
                    session.correct += 1
                else:
                    expected_san = board.san(move)
                    got_san = board.san(user_move) if user_move in board.legal_moves else user_input
                    print(f"  ✗ Incorrect. Expected: {expected_san} — you played: {got_san}")
                    session.incorrect += 1
                    session.mistakes.append({"line": line.name, "expected": expected_san, "got": got_san})
                    return False
            else:
                # Opponent's move — show it
                san = board.san(move)
                print(f"  Opponent plays: {san}")

            board.push(move)

        print("\n  ✓ Line complete!")
        session.lines_seen += 1
        return True

    def start_drill(self, n_rounds: int = 10):
        """Run an interactive CLI drill session."""
        session = DrillSession(colour=self.colour)
        lines_pool = self._filter_lines()
        print(f"\n♟  Opening Trainer — {n_rounds} rounds — "
              f"{'White' if self.colour == chess.WHITE else 'Black'}")
        print(f"   {len(lines_pool)} lines in pool.\n")

        for round_n in range(1, n_rounds + 1):
            line = random.choice(lines_pool)
            print(f"\n[Round {round_n}/{n_rounds}]")
            self.quiz_line(line, session)
            print(f"  Session accuracy: {session.accuracy:.0f}%  "
                  f"({session.correct}✓ / {session.incorrect}✗)")

        print("\n" + "="*55)
        print("  DRILL COMPLETE")
        print(f"  Accuracy : {session.accuracy:.1f}%")
        print(f"  Correct  : {session.correct}")
        print(f"  Incorrect: {session.incorrect}")
        if session.mistakes:
            print("\n  Mistakes to review:")
            for m in session.mistakes[:5]:
                print(f"    {m['line']}: expected {m['expected']}, played {m['got']}")
        print("="*55)
        return session

    # ------------------------------------------------------------------ #
    #  Lookup / study helpers                                              #
    # ------------------------------------------------------------------ #

    def lookup(self, moves: list[str]) -> list[RepertoireLine]:
        """Return lines whose prefix matches the given move sequence (UCI)."""
        results = []
        for line in self.lines:
            if line.moves[:len(moves)] == moves:
                results.append(line)
        return results

    def list_openings(self) -> None:
        for i, line in enumerate(self.lines, 1):
            print(f"  {i:>3}. [{line.eco}] {line.name}  ({len(line.moves)} moves)")
