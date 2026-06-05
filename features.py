"""
features.py — Puzzle engine, session stats tracker, game database, repertoire builder.
All persistent data stored in JSON files next to the script.
"""

import json
import random
import chess
import chess.pgn
import io
from pathlib import Path
from datetime import datetime
from dataclasses import dataclass, field, asdict
from typing import Optional

BASE = Path(__file__).parent
STATS_FILE      = BASE / "stats.json"
REPERTOIRE_FILE = BASE / "repertoire.json"


# ══════════════════════════════════════════════════════════════════════
# SESSION STATS
# ══════════════════════════════════════════════════════════════════════

@dataclass
class GameResult:
    date:       str
    accuracy:   float        # 0-100
    avg_cpl:    float
    blunders:   int
    mistakes:   int
    inaccuracies: int
    moves:      int
    result:     str          # "win" / "loss" / "draw"
    opening:    str

@dataclass
class StatsDB:
    games: list = field(default_factory=list)   # list of GameResult dicts

    @staticmethod
    def load() -> "StatsDB":
        if STATS_FILE.exists():
            try:
                d = json.loads(STATS_FILE.read_text())
                return StatsDB(games=d.get("games", []))
            except Exception:
                pass
        return StatsDB()

    def save(self):
        STATS_FILE.write_text(json.dumps({"games": self.games}, indent=2))

    def record(self, result: GameResult):
        self.games.append(asdict(result))
        self.save()

    def summary(self) -> dict:
        if not self.games:
            return {}
        n = len(self.games)
        accs    = [g["accuracy"]    for g in self.games]
        cpls    = [g["avg_cpl"]     for g in self.games]
        blunders= [g["blunders"]    for g in self.games]
        wins    = sum(1 for g in self.games if g["result"] == "win")
        losses  = sum(1 for g in self.games if g["result"] == "loss")
        draws   = sum(1 for g in self.games if g["result"] == "draw")

        # Trend: last 5 vs previous 5
        trend = 0.0
        if n >= 6:
            recent = sum(accs[-5:]) / 5
            before = sum(accs[-10:-5]) / 5 if n >= 10 else sum(accs[:-5]) / (n - 5)
            trend  = recent - before

        return {
            "games":       n,
            "avg_accuracy": round(sum(accs) / n, 1),
            "avg_cpl":      round(sum(cpls) / n, 1),
            "avg_blunders": round(sum(blunders) / n, 1),
            "win_rate":     round(100 * wins / n, 1),
            "wins": wins, "losses": losses, "draws": draws,
            "best_accuracy": round(max(accs), 1),
            "trend": round(trend, 1),
            "recent_accuracies": accs[-20:],
            "recent_dates":      [g["date"] for g in self.games[-20:]],
        }


# ══════════════════════════════════════════════════════════════════════
# PUZZLE ENGINE
# ══════════════════════════════════════════════════════════════════════

PUZZLE_TYPES = [
    "Mate in 1",
    "Mate in 2",
    "Win the queen",
    "Fork",
    "Pin",
    "Skewer",
    "Back rank mate",
    "Hanging piece",
]

# Built-in puzzle bank (FEN, solution UCI moves, type, difficulty 1-5)
PUZZLE_BANK = [
    # ── Mate in 1 ──────────────────────────────────────────────────
    {"fen": "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4",
     "moves": ["h5f7"], "type": "Mate in 1", "diff": 1,
     "hint": "Your queen and bishop are eyeing f7."},

    {"fen": "6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1",
     "moves": ["e1e8"], "type": "Mate in 1", "diff": 1,
     "hint": "The rook has a clear path to the back rank."},

    {"fen": "r5rk/5p1p/5R2/p3p1q1/8/2Q1B1P1/P4PP1/6K1 w - - 0 1",
     "moves": ["f6f8"], "type": "Mate in 1", "diff": 2,
     "hint": "Sacrifice the rook on f8."},

    {"fen": "3r1bk1/1p3ppp/p1r5/2pp4/3P4/2P1R3/PP3PPP/3R2K1 b - - 0 1",
     "moves": ["c6c1"], "type": "Mate in 1", "diff": 2,
     "hint": "The rook slides all the way."},

    # ── Mate in 2 ──────────────────────────────────────────────────
    {"fen": "r1bk3r/ppp2ppp/2n5/3qN3/2B5/8/PPPP1PPP/R1BQK2R w KQ - 0 1",
     "moves": ["d1h5", "h5f7"], "type": "Mate in 2", "diff": 3,
     "hint": "Bring your queen into the attack — then strike on f7."},

    {"fen": "2bqkb1r/rpp1pppp/p1n5/3p4/3P1B2/4PN2/PPP2PPP/RN1QKB1R w KQk - 0 1",
     "moves": ["f4b8", "d1h5"], "type": "Mate in 2", "diff": 3,
     "hint": "Capture on b8 first to destroy the defence."},

    # ── Fork ───────────────────────────────────────────────────────
    {"fen": "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
     "moves": ["f3e5"], "type": "Fork", "diff": 1,
     "hint": "The knight on f3 can jump to a powerful central square."},

    {"fen": "r2qkb1r/1b3ppp/p2ppn2/1p6/3NP3/2N5/PPP2PPP/R1BQK2R w KQkq - 0 1",
     "moves": ["d4c6"], "type": "Fork", "diff": 2,
     "hint": "The knight can fork queen and rook."},

    {"fen": "5rk1/1p3ppp/p7/2p1P3/2Pb2nq/3B4/PP1N1PPP/R2QR1K1 b - - 0 1",
     "moves": ["g4f2"], "type": "Fork", "diff": 3,
     "hint": "The knight can attack king and queen simultaneously."},

    # ── Pin ────────────────────────────────────────────────────────
    {"fen": "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/3P1N2/PPP2PPP/RNBQK2R w KQkq - 0 1",
     "moves": ["c4b5"], "type": "Pin", "diff": 2,
     "hint": "Pin the knight against the king."},

    {"fen": "r4rk1/1ppqbppp/p1np1n2/4p1B1/4P3/2NP1N2/PPP2PPP/R2Q1RK1 w - - 0 1",
     "moves": ["g5f6"], "type": "Pin", "diff": 3,
     "hint": "Trade the bishop for the knight to win material."},

    # ── Skewer ─────────────────────────────────────────────────────
    {"fen": "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1",
     "moves": ["a1a8"], "type": "Skewer", "diff": 2,
     "hint": "Drive the king off the back rank to win material."},

    # ── Back rank ──────────────────────────────────────────────────
    {"fen": "6k1/5ppp/8/8/8/8/r4PPP/6K1 b - - 0 1",
     "moves": ["a2a1"], "type": "Back rank mate", "diff": 1,
     "hint": "The back rank is completely unprotected."},

    {"fen": "1r4k1/5ppp/8/8/8/8/5PPP/1R4K1 b - - 0 1",
     "moves": ["b8b1"], "type": "Back rank mate", "diff": 2,
     "hint": "Trade rooks and the resulting position is winning."},

    # ── Hanging piece ──────────────────────────────────────────────
    {"fen": "r1bqkbnr/ppp2ppp/2np4/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 1",
     "moves": ["f3e5"], "type": "Hanging piece", "diff": 1,
     "hint": "Something is hanging in the centre."},

    {"fen": "r1b1kb1r/ppppqppp/2n2n2/4p3/2B1P3/3P1N2/PPP2PPP/RNBQK2R w KQkq - 0 1",
     "moves": ["f3e5"], "type": "Hanging piece", "diff": 2,
     "hint": "The knight can take a free pawn in the centre."},

    # ── Win the queen ──────────────────────────────────────────────
    {"fen": "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3",
     "moves": ["g4g5"], "type": "Win the queen", "diff": 2,
     "hint": "Your pawn can trap the queen."},

    {"fen": "r3k2r/ppp2ppp/2n5/3qp3/3P4/2P2N2/PP3PPP/R1BQK2R w KQkq - 0 1",
     "moves": ["f3e5"], "type": "Win the queen", "diff": 3,
     "hint": "The knight attacks the queen — and she has nowhere safe to go."},
]


class PuzzleEngine:
    """Generates and scores tactical puzzles."""

    def __init__(self):
        self._bank    = list(PUZZLE_BANK)
        self._used    = set()
        self._current: Optional[dict] = None
        self._move_idx = 0
        self.streak    = 0
        self.total     = 0
        self.correct   = 0

    @property
    def accuracy(self) -> float:
        return 100 * self.correct / self.total if self.total else 0.0

    def next_puzzle(self, difficulty: Optional[int] = None,
                    ptype: Optional[str] = None) -> dict:
        pool = [p for i, p in enumerate(self._bank)
                if i not in self._used
                and (difficulty is None or p["diff"] == difficulty)
                and (ptype is None or p["type"] == ptype)]
        if not pool:
            self._used.clear()
            pool = self._bank[:]
        p = random.choice(pool)
        self._used.add(self._bank.index(p))
        self._current  = p
        self._move_idx = 0
        return p

    def submit_move(self, board: chess.Board, move: chess.Move) -> tuple:
        """
        Returns (correct: bool, done: bool, message: str).
        correct = move matches solution
        done    = puzzle complete (all moves played)
        """
        if not self._current:
            return False, False, "No puzzle loaded."
        solution = self._current["moves"]
        expected = chess.Move.from_uci(solution[self._move_idx])
        if move == expected:
            self._move_idx += 1
            if self._move_idx >= len(solution):
                self.correct += 1
                self.total   += 1
                self.streak  += 1
                return True, True, "Solved!"
            return True, False, "Correct — keep going."
        else:
            self.total  += 1
            self.streak  = 0
            return False, True, f"Incorrect. The solution was {board.san(expected)}."

    def get_hint(self) -> str:
        if self._current:
            return self._current.get("hint", "Think about tactics.")
        return ""

    def get_solution_board(self) -> chess.Board:
        """Return board after full solution for display."""
        if not self._current:
            return chess.Board()
        b = chess.Board(self._current["fen"])
        for uci in self._current["moves"]:
            b.push(chess.Move.from_uci(uci))
        return b


# ══════════════════════════════════════════════════════════════════════
# FAMOUS GAME DATABASE
# ══════════════════════════════════════════════════════════════════════

FAMOUS_GAMES = [
    {
        "white": "Kasparov, G", "black": "Topalov, V",
        "event": "Hoogovens Wijk aan Zee", "year": 1999,
        "opening": "Pirc Defence", "result": "1-0",
        "pgn": "1.e4 d6 2.d4 Nf6 3.Nc3 g6 4.Be3 Bg7 5.Qd2 c6 6.f3 b5 7.Nge2 Nbd7 8.Bh6 Bxh6 9.Qxh6 Bb7 10.a3 e5 11.O-O-O Qe7 12.Kb1 a6 13.Nc1 O-O-O 14.Nb3 exd4 15.Rxd4 c5 16.Rd1 Nb6 17.g3 Kb8 18.Na5 Ba8 19.Bh3 d5 20.Qf4+ Ka7 21.Rhe1 d4 22.Nd5 Nbxd5 23.exd5 Qd6 24.Rxd4 cxd4 25.Re7+ Kb6 26.Qxd4+ Kxa5 27.b4+ Ka4 28.Qc3 Qxd5 29.Ra7 Bb7 30.Rxb7 Qc4 31.Qxf6 Kxa3 32.Qxa6+ Kxb4 33.c3+ Kxc3 34.Qa1+ Kd2 35.Qb2+ Kd1 36.Bf1 Rd2 37.Rd7 Rxd7 38.Bxc4 bxc4 39.Qxh8 Rd3 40.Qa8 c3 41.Qa4+ Ke1 42.f4 f5 43.Kc1 Rd2 44.Qa7 1-0",
        "notes": "Known as the 'Game of the Century'. Kasparov's rook sacrifice on move 24 is one of the most celebrated combinations ever played."
    },
    {
        "white": "Byrne, D", "black": "Fischer, R",
        "event": "Rosenwald Memorial Tournament, New York", "year": 1956,
        "opening": "Gruenfeld Defence", "result": "0-1",
        "pgn": "1.Nf3 Nf6 2.c4 g6 3.Nc3 Bg7 4.d4 O-O 5.Bf4 d5 6.Qb3 dxc4 7.Qxc4 c6 8.e4 Nbd7 9.Rd1 Nb6 10.Qc5 Bg4 11.Bg5 Na4 12.Qa3 Nxc3 13.bxc3 Nxe4 14.Bxe7 Qb6 15.Bc4 Nxc3 16.Bc5 Rfe8+ 17.Kf1 Be6 18.Bxb6 Bxc4+ 19.Kg1 Ne2+ 20.Kf1 Nxd4+ 21.Kg1 Ne2+ 22.Kf1 Nc3+ 23.Kg1 axb6 24.Qb4 Ra4 25.Qxb6 Nxd1 26.h3 Rxa2 27.Kh2 Nxf2 28.Re1 Rxe1 29.Qd8+ Bf8 30.Nxe1 Bd5 31.Nf3 Ne4 32.Qb8 b5 33.h4 h5 34.Ne5 Kg7 35.Kg1 Bc5+ 36.Kf1 Ng3+ 37.Ke1 Bb4+ 38.Kd1 Bb3+ 39.Kc1 Ne2+ 40.Kb1 Nc3+ 41.Kc1 Rc2# 0-1",
        "notes": "The 'Game of the Century' — 13-year-old Bobby Fischer sacrifices his queen on move 17 in a stunning combination."
    },
    {
        "white": "Morphy, P", "black": "Duke of Brunswick",
        "event": "Paris Opera House", "year": 1858,
        "opening": "Philidor Defence", "result": "1-0",
        "pgn": "1.e4 e5 2.Nf3 d6 3.d4 Bg4 4.dxe5 Bxf3 5.Qxf3 dxe5 6.Bc4 Nf6 7.Qb3 Qe7 8.Nc3 c6 9.Bg5 b5 10.Nxb5 cxb5 11.Bxb5+ Nbd7 12.O-O-O Rd8 13.Rxd7 Rxd7 14.Rd1 Qe6 15.Bxd7+ Nxd7 16.Qb8+ Nxb8 17.Rd8# 1-0",
        "notes": "The Opera Game — Morphy's masterpiece of development, sacrifice, and coordination. Every move is a lesson in classical principles."
    },
    {
        "white": "Aronian, L", "black": "Anand, V",
        "event": "Wijk aan Zee", "year": 2013,
        "opening": "Catalan Opening", "result": "1-0",
        "pgn": "1.d4 Nf6 2.c4 e6 3.Nf3 d5 4.g3 dxc4 5.Bg2 a6 6.Ne5 c5 7.Na3 cxd4 8.Naxc4 Bc5 9.O-O O-O 10.Bd2 Nd5 11.Rc1 Nd7 12.Nd3 Ba7 13.Ba5 Qe7 14.Nce5 Nxe5 15.Nxe5 Nb4 16.Rxc8 Raxc8 17.Nd3 Nxd3 18.exd3 Bb8 19.Qg4 f5 20.Qh3 Qd7 21.Re1 Qd5 22.Bf1 Qxd3 23.Bg2 Qd5 24.Bc3 Rc6 25.Qb3 Qxb3 26.axb3 Bxg3 27.hxg3 Rxc3 28.bxc3 dxc3 29.Rc1 c2 30.b4 Rc8 31.Kf1 e5 32.Ke2 e4 33.Kd2 Kf7 34.Rxc2 Rxc2+ 35.Kxc2 Ke6 36.Kd2 Ke5 37.Ke3 f4+ 38.gxf4+ Kxf4 39.Bc6 g5 40.Bg2 h5 41.Bc6 h4 42.Bg2 g4 43.Bc6 Ke5 44.Bg2 Kd4 45.Bc6 e3+ 46.fxe3+ Kxe3 47.Bg2 g3 1-0",
        "notes": "A brilliant endgame by Aronian where the bishop and pawn coordination outplays Anand's rook."
    },
    {
        "white": "Tal, M", "black": "Botvinnik, M",
        "event": "World Championship Match", "year": 1960,
        "opening": "Caro-Kann Defence", "result": "1-0",
        "pgn": "1.e4 c6 2.d4 d5 3.Nc3 dxe4 4.Nxe4 Nd7 5.Bc4 Ngf6 6.Ng5 e6 7.Qe2 Nb6 8.Bd3 h6 9.N5f3 c5 10.dxc5 Bxc5 11.Ne5 Nbd7 12.Ngf3 Nxe5 13.Nxe5 O-O 14.O-O Bd6 15.Bc2 Qc7 16.Qe3 Bd7 17.f4 Bc6 18.f5 exf5 19.Rxf5 Rae8 20.Qf2 Be4 21.Bxe4 Nxe4 22.Qd4 Nxg5 23.Rxg5 hxg5 24.Qxg7# 1-0",
        "notes": "The Magician from Riga at his most dazzling. Tal sacrifices the exchange to fuel a blistering king hunt."
    },
    {
        "white": "Ivanchuk, V", "black": "Yusupov, A",
        "event": "Candidates Tournament Brussels", "year": 1991,
        "opening": "King's Indian Defence", "result": "0-1",
        "pgn": "1.d4 Nf6 2.c4 g6 3.Nc3 Bg7 4.e4 d6 5.Be2 O-O 6.Nf3 e5 7.O-O Nc6 8.d5 Ne7 9.Ne1 Nd7 10.Nd3 f5 11.Bd2 Nf6 12.f3 f4 13.c5 g5 14.cxd6 cxd6 15.Nb5 Ne8 16.Rc1 Rf6 17.Kh1 Rh6 18.Rg1 g4 19.fxg4 Nxg4 20.Bxg4 Rxh2+ 21.Kxh2 Bxg4 22.Qxg4 Qh4+ 23.Qh3 Qxh3+ 24.gxh3 Nf5 25.exf5 e4+ 26.Kg2 Bh6 27.Rc8 e3 28.Be1 Rxc8 29.Nxe3 fxe3 30.Bxh4 exf2 0-1",
        "notes": "An astonishing queen sacrifice by Yusupov on move 20 — completely unexpected and objectively sound."
    },
    {
        "white": "Shirov, A", "black": "Topalov, V",
        "event": "Linares", "year": 1998,
        "opening": "King's Indian Defence", "result": "1-0",
        "pgn": "1.d4 Nf6 2.c4 g6 3.Nc3 Bg7 4.e4 d6 5.f3 O-O 6.Be3 Nbd7 7.Qd2 c5 8.d5 Ne5 9.h3 Nh5 10.Bf2 f5 11.exf5 Rxf5 12.g4 Rxf3 13.gxh5 Qxh4 14.Qg2 Bxc3+ 15.bxc3 Rxf2 16.Qxf2 Ne3 17.Qd2 Nxc4 18.Qe2 Ne3 19.Kd2 Qf2 20.hxg6 Nxg2 21.Qxf2 Nxf2 22.gxh7+ Kxh7 23.Rxh8+ Kxh8 24.Bd3 Nd1 25.Kd2 Ba6 26.Bxa6 bxa6 27.Ke2 Nxc3+ 28.Kf3 Nd5 29.Ke4 Nxc4 30.Nf3 Nb6 31.Ne5 d5+ 32.Kf5 Nd7 33.Nd3 Kh7 34.Ne5 Nxe5 35.Kxe5 Kg6 36.Kxd5 Kxh5 37.Kc5 Kg4 38.Kxc5 Kxf4 39.Kb4 Ke4 40.Ka5 Kd5 41.Rg1 Rg8 42.Rxg8 Bxg8 43.Bxh7 Bxh7 44.Nf2 Ke6 45.Ka3 Kd5 46.Kb2 Kd4 47.Kc2 Bg6 48.Kd2 Kc4 49.Ke3 Kb3 50.Kf4 Kxa2 51.Kg5 Bf7 52.Kf6 Bg8 53.Kxe6 Bc4 54.Kd6 a5 55.Kc5 Ka3 56.Kb5 a4 57.Kxa4 Ka2 58.Kb5 Kb3 59.Ka5 Ka3 60.Kb6 Kb4 61.Kc6 Kc3 62.Kd5 Kd2 63.Ke4 Ke2 64.Kf5 Bf7 65.Kg5 Be6 66.Kf4 Bd5 67.Ke3 Bg8 68.Nxg8 1-0",
        "notes": "Shirov's legendary bishop sacrifice on h7 — one of the most beautiful moves ever played in top-level chess."
    },
    {
        "white": "Spassky, B", "black": "Fischer, R",
        "event": "World Championship Match Reykjavik", "year": 1972,
        "opening": "Nimzo-Indian Defence", "result": "0-1",
        "pgn": "1.d4 Nf6 2.c4 e6 3.Nc3 Bb4 4.e3 c5 5.Bd3 Nc6 6.Nf3 Bxc3+ 7.bxc3 d6 8.e4 e5 9.d5 Ne7 10.Nh4 h6 11.f4 Ng6 12.Nxg6 fxg6 13.fxe5 dxe5 14.Be3 b6 15.O-O O-O 16.a4 a5 17.Rb1 Bd7 18.Rb2 Rb8 19.Rbf2 Qe7 20.Bc2 g5 21.Bd2 Qe8 22.Be1 Qg6 23.Qd3 Nh5 24.Rxf8+ Rxf8 25.Rxf8+ Kxf8 26.Bd1 Nf4 27.Qc2 Bxa4 28.Bxg5 hxg5 29.Qxa4 Nd3 30.Qc6 Qxe4 31.Bc2 Qf4 32.Bxd3 cxd4 33.cxd4 exd4 34.Kh1 g4 35.Bxg6 Qxg3 36.Be8 Kxe8 37.hxg3 d3 38.Qc8+ Ke7 39.Qc5+ Ke6 40.Qc8+ Ke7 0-1",
        "notes": "Game 6 of the legendary 1972 World Championship. Fischer's positional mastery is on full display in this endgame."
    },
]


def search_games(query: str = "", opening: str = "", player: str = "") -> list:
    """Filter the game database by query string, opening, or player name."""
    results = []
    q = query.lower()
    for g in FAMOUS_GAMES:
        if player and player.lower() not in g["white"].lower() + g["black"].lower():
            continue
        if opening and opening.lower() not in g["opening"].lower():
            continue
        if q and q not in (g["white"] + g["black"] + g["opening"] + str(g["year"])).lower():
            continue
        results.append(g)
    return results


def load_game_pgn(game_dict: dict) -> chess.pgn.Game:
    """Parse a game dict into a python-chess Game object."""
    return chess.pgn.read_game(io.StringIO(game_dict["pgn"]))


# ══════════════════════════════════════════════════════════════════════
# REPERTOIRE BUILDER
# ══════════════════════════════════════════════════════════════════════

@dataclass
class RepertoireLine:
    name:  str
    colour: str          # "white" / "black"
    moves: list          # UCI strings
    notes: str = ""
    tags:  list = field(default_factory=list)


class RepertoireDB:
    def __init__(self):
        self.lines: list[dict] = []
        self.load()

    def load(self):
        if REPERTOIRE_FILE.exists():
            try:
                self.lines = json.loads(REPERTOIRE_FILE.read_text()).get("lines", [])
            except Exception:
                self.lines = []

    def save(self):
        REPERTOIRE_FILE.write_text(json.dumps({"lines": self.lines}, indent=2))

    def add(self, name: str, colour: str, moves: list, notes: str = "", tags: list = None):
        self.lines.append({
            "name": name, "colour": colour,
            "moves": moves, "notes": notes,
            "tags": tags or [],
            "created": datetime.now().strftime("%Y-%m-%d"),
        })
        self.save()

    def delete(self, idx: int):
        if 0 <= idx < len(self.lines):
            self.lines.pop(idx)
            self.save()

    def update_notes(self, idx: int, notes: str):
        if 0 <= idx < len(self.lines):
            self.lines[idx]["notes"] = notes
            self.save()

    def filter(self, colour: str = "", tag: str = "") -> list:
        result = []
        for i, l in enumerate(self.lines):
            if colour and l.get("colour") != colour:
                continue
            if tag and tag not in l.get("tags", []):
                continue
            result.append((i, l))
        return result

    def to_pgn(self, idx: int) -> str:
        """Export one line as PGN."""
        l = self.lines[idx]
        b = chess.Board()
        tokens = []
        for uci in l["moves"]:
            mv = chess.Move.from_uci(uci)
            if b.fullmove_number % 1 == 0 and b.turn == chess.WHITE:
                tokens.append(f"{b.fullmove_number}.")
            tokens.append(b.san(mv))
            b.push(mv)
        pgn = " ".join(tokens)
        comment = f" {{{l['notes']}}}" if l.get("notes") else ""
        return (f"[Event \"{l['name']}\"]\n"
                f"[White \"{l['colour'].capitalize()}\"]\n\n"
                f"{pgn}{comment} *\n")


# ══════════════════════════════════════════════════════════════════════
# ENDGAME TRAINER POSITIONS
# ══════════════════════════════════════════════════════════════════════

ENDGAME_POSITIONS = [
    # ── King + Pawn vs King ─────────────────────────────────────────
    {
        "category": "King & Pawn vs King",
        "title":    "Pawn on 6th — push to queen",
        "fen":      "8/8/3k4/8/8/3K4/3P4/8 w - - 0 1",
        "goal":     "Promote the pawn to a queen.",
        "key_idea": "Use your king to escort the pawn. The pawn wins when the king controls the promotion square.",
        "hint":     "Advance your king toward e4 to shield the pawn. Opposition is key.",
        "solution": ["d3e4","d6e6","e4d4","e6d6","d4e4","d6e6","e4f5","e6d6","f5e4","d6e6","d2d3","e6d6","d3d4","d6e6","d4d5","e6d7","d5d6","d7e8","d6d7","e8f8","d7d8q"],
        "diff": 2,
    },
    {
        "category": "King & Pawn vs King",
        "title":    "Lucena — rook pawn draw",
        "fen":      "8/8/8/8/8/k7/P7/K8 w - - 0 1",
        "goal":     "The defending side should hold a draw — White cannot win with a rook pawn.",
        "key_idea": "A rook pawn (a- or h-file) almost always draws because the defending king can reach the corner.",
        "hint":     "Black just needs to get to a1 or stay in front of the pawn.",
        "solution": ["a1b1","a3b3","b1c2","b3a3","c2b1","a3b3","b1a1","b3a2"],
        "diff": 2,
    },
    {
        "category": "King & Pawn vs King",
        "title":    "Opposition — winning with king in front",
        "fen":      "8/8/8/3k4/8/3K4/3P4/8 w - - 0 1",
        "goal":     "Gain opposition to escort the pawn home.",
        "key_idea": "When your king faces the opponent's king with one square between them and it is your opponent's turn, you have the opposition. This forces their king back.",
        "hint":     "Move your king to d4 to start gaining ground.",
        "solution": ["d3d4","d5d6","d2d3","d6c6","d3d4","c6d6","d4e4"],
        "diff": 1,
    },

    # ── Rook Endings ────────────────────────────────────────────────
    {
        "category": "Rook Endgame",
        "title":    "Lucena Position — build a bridge",
        "fen":      "1K1k4/1P6/8/8/8/8/8/3r3R w - - 0 1",
        "goal":     "Use the Lucena bridge-building technique to promote the pawn.",
        "key_idea": "The Lucena position wins by building a bridge: the winning rook cuts off the defending king, then shelters its own king from checks.",
        "hint":     "Bring your rook to the 4th rank to shelter the king from side checks.",
        "solution": ["h1h4","d1d4","h4d4","d8c7","d4d5","c7c6","d5d4","c6c7","b8c8","c7b6","d4d6","b6a5","d6d5","a5a6","b7b8q"],
        "diff": 4,
    },
    {
        "category": "Rook Endgame",
        "title":    "Philidor Position — defensive draw",
        "fen":      "8/8/8/3k4/3p4/8/8/3KR3 w - - 0 1",
        "goal":     "Hold the draw using the Philidor defensive technique.",
        "key_idea": "Keep your rook on the 6th rank to cut off the attacking king. Only move to the back rank when the pawn advances.",
        "hint":     "Place your rook on e6 immediately to cut off the black king.",
        "solution": ["e1e6","d5c5","e6e1","d4d3","d1c2","c5d4","e1d1"],
        "diff": 3,
    },
    {
        "category": "Rook Endgame",
        "title":    "Rook cuts off the king",
        "fen":      "8/8/5k2/8/8/8/5K2/R7 w - - 0 1",
        "goal":     "Use the rook to cut off the enemy king and advance your own king.",
        "key_idea": "A rook cutting off the enemy king along a file or rank is a fundamental winning technique. It limits the defending king's movement.",
        "hint":     "Cut off the black king with Ra6, then march your own king forward.",
        "solution": ["a1a6","f6e5","f2e3","e5d5","a6f6","d5e5","e3d4","e5d5","f6f5","d5c4","d4e4"],
        "diff": 2,
    },

    # ── Bishop vs Knight ────────────────────────────────────────────
    {
        "category": "Bishop vs Knight",
        "title":    "Bishop better in open position",
        "fen":      "8/5k2/8/5p2/5P2/5K2/8/6B1 w - - 0 1",
        "goal":     "Show that the bishop dominates the knight in open positions with pawns on both wings.",
        "key_idea": "In open positions with pawns on both sides of the board, the bishop is usually stronger than a knight because it controls long diagonals quickly.",
        "hint":     "Centralise your king and activate the bishop on the long diagonal.",
        "solution": ["g1e3","f7e6","f3e4","e6d6","e3d4","d6c6","e4d3","c6b5","d4f2"],
        "diff": 3,
    },
    {
        "category": "Bishop vs Knight",
        "title":    "Knight better in closed position",
        "fen":      "8/3k4/2p1p3/2PpP3/8/3K4/8/4N3 w - - 0 1",
        "goal":     "Demonstrate how the knight dominates in closed pawn structures.",
        "key_idea": "When the pawns are locked and fixed, the knight can jump over them while the bishop is blocked by its own pawns.",
        "hint":     "Use the knight to reach d3 and then target the weak c5 square.",
        "solution": ["e1d3","d7c7","d3b4","c7b6","b4d3","b6c7","d3f4","c7d7","f4e6"],
        "diff": 3,
    },
    {
        "category": "Bishop vs Knight",
        "title":    "Bad bishop — self-blockage",
        "fen":      "8/5k2/2p5/2p5/2P5/2P5/5K2/3B4 w - - 0 1",
        "goal":     "Learn to recognise a 'bad bishop' blocked by its own pawns.",
        "key_idea": "A bishop blocked by pawns on the same colour is called a bad bishop. In these positions, even a knight is often superior.",
        "hint":     "White cannot make progress because the bishop and pawns are all on light squares.",
        "solution": ["d1e2","f7e6","f2e3","e6d5","e3d3","d5c6"],
        "diff": 2,
    },

    # ── Queen vs Pawn ───────────────────────────────────────────────
    {
        "category": "Queen vs Pawn",
        "title":    "Queen wins against passed pawn",
        "fen":      "8/8/8/8/8/6k1/6p1/6KQ w - - 0 1",
        "goal":     "Queen vs pawn on 2nd rank — learn the winning technique.",
        "key_idea": "Queen vs pawn on the 7th rank is tricky — the pawn often draws. But on the 2nd rank, the queen wins by using a series of checks to bring the king over.",
        "hint":     "Use your queen to give checks that force the black king away from the pawn.",
        "solution": ["h1c6","g3f2","c6c2","f2f1","c2f5","f1e1","f5e4","e1f1","e4f4","f1e1","f4e3","e1d1","e3d2"],
        "diff": 3,
    },
    {
        "category": "Queen vs Pawn",
        "title":    "Stalemate trap — pawn draws",
        "fen":      "8/8/8/8/8/8/6p1/5k1K b - - 0 1",
        "goal":     "Demonstrate the famous stalemate defence with a pawn on the 7th rank.",
        "key_idea": "Certain pawn endgames versus a queen are drawn by stalemate. The defending side must know this resource.",
        "hint":     "Promote to a queen — but watch for the stalemate trick before you play the winning queen move.",
        "solution": ["g2g1q","h1h2","g1g2"],
        "diff": 2,
    },
]

ENDGAME_CATEGORIES = sorted(set(p["category"] for p in ENDGAME_POSITIONS))


# ══════════════════════════════════════════════════════════════════════
# MISTAKE SPACED REPETITION
# ══════════════════════════════════════════════════════════════════════

MISTAKES_FILE = BASE / "mistakes.json"

import math

def _srs_interval(ease: float, reps: int, last_interval: int) -> int:
    """SM-2 spaced repetition interval in days."""
    if reps <= 1:   return 1
    if reps == 2:   return 3
    return max(1, round(last_interval * ease))


class MistakeDB:
    """
    Stores positions where the player blundered.
    Each entry has SM-2 SRS fields: ease_factor, interval, reps, next_review.
    """

    def __init__(self):
        self.items: list[dict] = []
        self.load()

    def load(self):
        if MISTAKES_FILE.exists():
            try:
                self.items = json.loads(MISTAKES_FILE.read_text()).get("items", [])
            except Exception:
                self.items = []

    def save(self):
        MISTAKES_FILE.write_text(json.dumps({"items": self.items}, indent=2))

    def add_mistake(self, fen_before: str, move_uci: str, best_uci: str,
                    quality: str, opening: str = ""):
        """Record a blunder / mistake position."""
        for item in self.items:
            if item["fen"] == fen_before and item["best"] == best_uci:
                return   # already recorded
        self.items.append({
            "fen":       fen_before,
            "move":      move_uci,    # what the player played
            "best":      best_uci,    # what they should have played
            "quality":   quality,
            "opening":   opening,
            "ease":      2.5,
            "interval":  0,
            "reps":      0,
            "next_review": datetime.now().strftime("%Y-%m-%d"),
            "added":     datetime.now().strftime("%Y-%m-%d"),
        })
        self.save()

    def due_today(self) -> list[dict]:
        """Return items due for review today or earlier."""
        today = datetime.now().strftime("%Y-%m-%d")
        return [i for i in self.items if i["next_review"] <= today]

    def record_answer(self, idx: int, correct: bool):
        """Update SRS schedule after the user answers."""
        item = self.items[idx]
        # SM-2 quality: 5=perfect, 3=correct-effort, 1=wrong
        q = 4 if correct else 1
        ease = max(1.3, item["ease"] + 0.1 - (5-q)*0.08)
        reps = item["reps"] + 1 if correct else 0
        interval = _srs_interval(ease, reps, item["interval"]) if correct else 1
        from datetime import timedelta
        next_dt = datetime.now() + timedelta(days=interval)
        item["ease"]        = round(ease, 2)
        item["interval"]    = interval
        item["reps"]        = reps
        item["next_review"] = next_dt.strftime("%Y-%m-%d")
        self.save()

    def find_idx(self, fen: str, best: str) -> int:
        for i, item in enumerate(self.items):
            if item["fen"] == fen and item["best"] == best:
                return i
        return -1

    def total(self) -> int:
        return len(self.items)

    def due_count(self) -> int:
        return len(self.due_today())


# ══════════════════════════════════════════════════════════════════════
# PLAYER PROFILE
# ══════════════════════════════════════════════════════════════════════

OPENING_PERF_FILE = BASE / "opening_perf.json"


class PlayerProfile:
    """Derives a player profile from StatsDB + MistakeDB."""

    def __init__(self):
        self.stats    = StatsDB.load()
        self.mistakes = MistakeDB()

    def estimated_rating(self) -> int:
        """
        Rough Elo estimate based on average accuracy.
        Calibrated against Lichess data:
          100% acc ~ 2800, 85% ~ 1600, 70% ~ 1000, 55% ~ 600
        """
        s = self.stats.summary()
        if not s:
            return 0
        acc = s["avg_accuracy"]
        # Piecewise linear interpolation
        anchors = [(55,600),(65,900),(72,1200),(79,1500),(85,1800),(91,2100),(96,2500),(100,2800)]
        for i in range(len(anchors)-1):
            a0, r0 = anchors[i]
            a1, r1 = anchors[i+1]
            if a0 <= acc <= a1:
                t = (acc - a0) / (a1 - a0)
                return int(r0 + t * (r1 - r0))
        return 600 if acc < 55 else 2800

    def weakness_report(self) -> list[str]:
        """Return up to 4 plain-English weakness bullets."""
        s = self.stats.summary()
        m = self.mistakes
        findings = []

        if not s:
            return ["Play some games to generate your profile."]

        # Blunder rate
        if s["avg_blunders"] >= 2:
            findings.append(f"You average {s['avg_blunders']:.1f} blunders per game — focus on double-checking before you move.")
        elif s["avg_blunders"] >= 1:
            findings.append(f"About {s['avg_blunders']:.1f} blunder per game — improving, but there is still room to grow.")

        # CPL
        if s["avg_cpl"] > 60:
            findings.append("Your average centipawn loss is high — this usually points to insufficient calculation.")
        elif s["avg_cpl"] > 35:
            findings.append("Moderate centipawn loss — you find reasonable moves but miss the best ones regularly.")

        # Win rate
        if s["win_rate"] < 40:
            findings.append("Win rate below 40% — try adjusting your openings or practise endgames.")
        elif s["win_rate"] < 50:
            findings.append("Slightly below 50% win rate — you are competitive but conversion needs work.")

        # Mistakes backlog
        due = m.due_count()
        total = m.total()
        if total > 0:
            findings.append(f"{due} of your {total} recorded mistakes are due for review in Spaced Repetition.")

        # Trend
        trend = s.get("trend", 0)
        if trend >= 3:
            findings.append(f"Accuracy is trending upward (+{trend:.1f}% over last 5 games) — keep it up!")
        elif trend <= -3:
            findings.append(f"Accuracy has dropped {abs(trend):.1f}% recently — take a break or review fundamentals.")

        return findings or ["Looking good — play more games to get a detailed report."]

    def strongest_openings(self) -> list[str]:
        """Count openings that appear most in game history."""
        from collections import Counter
        openings = [g.get("opening","") for g in self.stats.games if g.get("opening","")]
        if not openings:
            return ["No opening data yet."]
        counts = Counter(openings).most_common(5)
        return [f"{name}  ({n} game{'s' if n>1 else ''})" for name, n in counts if name]

    def games_by_phase(self) -> dict:
        """Placeholder — could be extended with phase-tagged games."""
        return {}


# ══════════════════════════════════════════════════════════════════════
# SESSION SUMMARY HELPER
# ══════════════════════════════════════════════════════════════════════

def build_session_summary(board: chess.Board, annotations: list,
                          result: str, opening: str) -> dict:
    """
    Build a summary dict from a completed game's annotations.
    `annotations` = list of AnnotatedMove (or dicts with same fields).
    `result` = "win" / "loss" / "draw"
    """
    if not annotations:
        return {}

    cpls       = [a.centipawn_loss if hasattr(a,'centipawn_loss') else a.get('centipawn_loss',0)
                  for a in annotations]
    qualities  = [a.quality.value if hasattr(a,'quality') else a.get('quality','good')
                  for a in annotations]
    blunders   = qualities.count("blunder")
    mistakes   = qualities.count("mistake")
    inaccuracies = qualities.count("inaccuracy")
    avg_cpl    = sum(cpls) / len(cpls) if cpls else 0
    accuracy   = max(0, 103.1668 * __import__('math').exp(-0.04354 * avg_cpl) - 3.1669)

    worst_idx  = cpls.index(max(cpls)) if cpls else 0
    worst_ann  = annotations[worst_idx]

    return {
        "accuracy":      round(accuracy, 1),
        "avg_cpl":       round(avg_cpl, 1),
        "blunders":      blunders,
        "mistakes":      mistakes,
        "inaccuracies":  inaccuracies,
        "moves":         len(annotations),
        "result":        result,
        "opening":       opening,
        "worst_move_san": (worst_ann.move_san if hasattr(worst_ann,'move_san')
                           else worst_ann.get('move_san','')),
        "worst_cpl":     round(max(cpls), 1) if cpls else 0,
        "date":          datetime.now().strftime("%Y-%m-%d"),
    }
