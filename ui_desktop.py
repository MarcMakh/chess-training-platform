"""
ui_desktop.py — Tkinter desktop GUI for the Chess Training System.

Run:  python ui_desktop.py

Tabs:
  • Play     — interactive game vs Stockfish with eval bar
  • Analyse  — load a PGN, see annotated moves + accuracy
  • Drill    — opening repertoire trainer
  • Predict  — blunder probability for any FEN
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import math, time as _time
import chess
import chess.pgn
import threading
import queue
import io
import json
import os
from pathlib import Path

# ── Safe poll reschedule helper ─────────────────────────────────────
def _safe_after(widget, ms: int, fn):
    """Schedule fn() only if widget still exists. Prevents TclError on tab cleanup."""
    try:
        if widget.winfo_exists():
            widget.after(ms, fn)
    except Exception:
        pass

# ── Config: saves engine paths to config.json next to this script ────
CONFIG_FILE = Path(__file__).parent / "config.json"

# ── Default configuration (applied on first run and for missing keys) ──
DEFAULT_CONFIG = {
    "stockfish_path":    "",
    "lc0_path":          "",
    "lc0_weights":       "",
    "anthropic_api_key": "",
    # Voice
    "voice_key":         "Coach Arthur  (warm American)",
    "voice_enabled":     True,
    # Play tab defaults
    "default_difficulty":"Intermediate (~1700)",
    "default_colour":    "white",
    "default_engine":    "stockfish",
    "default_time_ctrl": "Unlimited",
    "default_theme":     "Classic Green",
    # Coach tab defaults
    "coach_difficulty":  "Intermediate (~1700)",
    "coach_voice":       True,
    # Usernames
    "lichess_username":  "",
    "chesscom_username": "",
}

def _auto_detect_stockfish() -> str:
    """Try common Windows install locations for stockfish.exe."""
    candidates = [
        Path(__file__).parent / "stockfish.exe",
        Path(__file__).parent / "stockfish" / "stockfish.exe",
        Path("C:/engines/stockfish/stockfish.exe"),
        Path("C:/Program Files/stockfish/stockfish.exe"),
        Path("C:/Users") / os.environ.get("USERNAME","") / "stockfish" / "stockfish.exe",
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    return ""

def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)   # start from defaults
    if CONFIG_FILE.exists():
        try:
            saved = json.loads(CONFIG_FILE.read_text())
            cfg.update(saved)    # overlay saved values on top of defaults
        except Exception:
            pass
    # Auto-detect Stockfish if path is blank
    if not cfg.get("stockfish_path"):
        detected = _auto_detect_stockfish()
        if detected:
            cfg["stockfish_path"] = detected
            save_config(cfg)
    return cfg

def save_config(cfg: dict):
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))

CFG = load_config()

# ── Global VoiceCoach instance (lazy-initialised on first use) ────────
_VOICE_COACH = None

def get_voice_coach() -> "VoiceCoach":
    global _VOICE_COACH
    if _VOICE_COACH is None:
        from voice_coach import VoiceCoach, DEFAULT_VOICE
        key     = CFG.get("voice_key", DEFAULT_VOICE)
        api_key = CFG.get("anthropic_api_key", "")
        _VOICE_COACH = VoiceCoach(voice_key=key, api_key=api_key)
    return _VOICE_COACH

# ── Colours & fonts — chess.com inspired ───────────────────────────
# Chrome / panels
BG           = "#262421"   # dark brown (chess.com sidebar)
BG2          = "#302E2B"   # panel bg
BG3          = "#3D3A36"   # input / hover
ACCENT       = "#81B64C"   # chess.com green
ACCENT2      = "#F6F669"   # yellow accent
GREEN        = "#81B64C"
YELLOW       = "#F6F669"
RED          = "#E84040"
MUTED        = "#888580"
FG           = "#DEDAD6"   # primary text
FG2          = "#B0ACA8"   # secondary text

# Board — chess.com Classic Green
LIGHT_SQ     = "#EEEED2"   # cream
DARK_SQ      = "#769656"   # forest green
SEL_SQ       = "#F6F669"   # selected piece (yellow)
LAST_FROM    = "#CDD16F"   # last move from-square
LAST_TO      = "#AAA23A"   # last move to-square
LAST_MOVE_SQ = "#AAA23A"   # alias used elsewhere
HIGHLIGHT_SQ = "#829E52"   # legal move dot tint
CHECK_SQ     = "#CC3333"   # king in check

# Quality colours (move annotations)
QUALITY_COLOUR = {
    "brilliant":  "#1BACA6",
    "best":       "#81B64C",
    "good":       "#81B64C",
    "inaccuracy": "#F0C15F",
    "mistake":    "#E87820",
    "blunder":    "#E84040",
}
QUALITY_ICON = {
    "brilliant": "!!", "best": "!",  "good":       "",
    "inaccuracy": "?!", "mistake": "?", "blunder": "??",
}

# Unicode pieces
PIECE_UNICODE = {
    (chess.PAWN,   chess.WHITE): "♙", (chess.PAWN,   chess.BLACK): "♟",
    (chess.KNIGHT, chess.WHITE): "♘", (chess.KNIGHT, chess.BLACK): "♞",
    (chess.BISHOP, chess.WHITE): "♗", (chess.BISHOP, chess.BLACK): "♝",
    (chess.ROOK,   chess.WHITE): "♖", (chess.ROOK,   chess.BLACK): "♜",
    (chess.QUEEN,  chess.WHITE): "♕", (chess.QUEEN,  chess.BLACK): "♛",
    (chess.KING,   chess.WHITE): "♔", (chess.KING,   chess.BLACK): "♚",
}

FONT_MONO  = ("Consolas", 11)

# ── Board themes ──────────────────────────────────────────────────
BOARD_THEMES = {
    "Classic Green":  ("#EEEED2", "#769656"),
    "Walnut Brown":   ("#F0D9B5", "#B58863"),
    "Blue Ocean":     ("#DEE3E6", "#788FA5"),
    "Midnight":       ("#706677", "#3D2B4E"),
    "Tournament":     ("#E8E9B0", "#6D8B3A"),
}
CURRENT_THEME = ["Classic Green"]  # mutable so widgets can share it

# ── Opening name book (ECO prefix lookup) ─────────────────────────
OPENING_NAMES = [
    (["e2e4"],                          "King's Pawn"),
    (["e2e4","e7e5"],                   "Open Game"),
    (["e2e4","e7e5","g1f3","b8c6","f1b5"],"Ruy Lopez"),
    (["e2e4","e7e5","g1f3","b8c6","f1c4"],"Italian Game"),
    (["e2e4","e7e5","g1f3","b8c6","d2d4"],"Scotch Game"),
    (["e2e4","e7e5","f2f4"],            "King's Gambit"),
    (["e2e4","c7c5"],                   "Sicilian Defence"),
    (["e2e4","c7c5","g1f3","d7d6","d2d4","c5d4","f3d4","g8f6","b1c3","a7a6"],"Sicilian Najdorf"),
    (["e2e4","c7c5","g1f3","b8c6"],    "Sicilian, Classical"),
    (["e2e4","e7e6"],                   "French Defence"),
    (["e2e4","e7e6","d2d4","d7d5","b1c3","f8b4"],"French, Winawer"),
    (["e2e4","c7c6"],                   "Caro-Kann Defence"),
    (["e2e4","d7d6"],                   "Pirc Defence"),
    (["d2d4"],                          "Queen's Pawn"),
    (["d2d4","d7d5","c2c4"],            "Queen's Gambit"),
    (["d2d4","d7d5","c2c4","d5c4"],    "Queen's Gambit Accepted"),
    (["d2d4","d7d5","c2c4","e7e6"],    "Queen's Gambit Declined"),
    (["d2d4","g8f6","c2c4","g7g6","b1c3","f8g7","e2e4","d7d6"],"King's Indian Defence"),
    (["d2d4","g8f6","c2c4","e7e6","b1c3","f8b4"],"Nimzo-Indian Defence"),
    (["d2d4","g8f6","c2c4","e7e6","g1f3","b7b6"],"Queen's Indian Defence"),
    (["d2d4","f7f5"],                   "Dutch Defence"),
    (["c2c4"],                          "English Opening"),
    (["g1f3"],                          "Reti Opening"),
]

_opening_cache: dict = {}   # fen -> name, small LRU by hand

def get_opening_name(board: chess.Board) -> str:
    # Cache by move count + last move UCI (cheaper than full FEN)
    depth = min(len(board.move_stack), 20)
    stack = tuple(m.uci() for m in list(board.move_stack)[:depth])
    if stack in _opening_cache:
        return _opening_cache[stack]
    moves = list(stack)
    best = ""
    for line, name in OPENING_NAMES:
        if moves[:len(line)] == line and len(line) > len(best.split(",")[0] if best else ""):
            best = name
    if len(_opening_cache) > 1000:   # bound cache size
        _opening_cache.clear()
    _opening_cache[stack] = best
    return best

# ── Sound engine (realistic wooden board sounds via numpy synthesis) ─
import threading as _threading
try:
    import winsound as _ws
    _WINSOUND = True
except ImportError:
    _WINSOUND = False

try:
    from sound_engine import (sound_move, sound_capture, sound_check,
                               sound_castle, sound_promote, sound_end,
                               init as _sound_init)
    _sound_init()        # pre-synthesise all sounds in a background thread
    _SOUND_ENGINE_OK = True
except Exception:
    _SOUND_ENGINE_OK = False

if not _SOUND_ENGINE_OK:
    # Fallback: winsound beeps on Windows, silent on other platforms
    def _play_sound(freq: int, dur: int):
        if not _WINSOUND: return
        try: _threading.Thread(target=lambda: _ws.Beep(freq, dur), daemon=True).start()
        except Exception: pass
    def sound_move():    _play_sound(880, 60)
    def sound_capture(): _play_sound(440, 90)
    def sound_check():   _play_sound(660, 120)
    def sound_castle():  _play_sound(740, 90)
    def sound_promote(): _play_sound(1047, 120)
    def sound_end():
        for f in (523, 659, 784):
            _play_sound(f, 160)

FONT_BOLD  = ("Segoe UI", 11, "bold")
FONT_SMALL = ("Segoe UI", 9)
FONT_LG    = ("Segoe UI", 14, "bold")
FONT_TITLE = ("Segoe UI", 18, "bold")

# ── Light / dark theme palettes ───────────────────────────────────────
DARK_PALETTE = {
    "BG":"#262421","BG2":"#302E2B","BG3":"#3D3A36",
    "FG":"#DEDAD6","FG2":"#B0ACA8","MUTED":"#888580",
    "ACCENT":"#81B64C","GREEN":"#81B64C","RED":"#E84040","YELLOW":"#F6F669",
    "LIGHT_SQ":"#EEEED2","DARK_SQ":"#769656",
}
LIGHT_PALETTE = {
    "BG":"#F8F6F1","BG2":"#EEEBE4","BG3":"#E0DDD5",
    "FG":"#1A1A1A","FG2":"#444444","MUTED":"#888888",
    "ACCENT":"#4A7C2E","GREEN":"#4A7C2E","RED":"#CC2222","YELLOW":"#CC8800",
    "LIGHT_SQ":"#F0D9B5","DARK_SQ":"#B58863",
}
IS_DARK_MODE = [True]

def apply_palette(palette: dict):
    global BG,BG2,BG3,FG,FG2,MUTED,ACCENT,GREEN,RED,YELLOW,LIGHT_SQ,DARK_SQ
    BG=palette["BG"]; BG2=palette["BG2"]; BG3=palette["BG3"]
    FG=palette["FG"]; FG2=palette["FG2"]; MUTED=palette["MUTED"]
    ACCENT=palette["ACCENT"]; GREEN=palette["GREEN"]; RED=palette["RED"]
    YELLOW=palette["YELLOW"]; LIGHT_SQ=palette["LIGHT_SQ"]; DARK_SQ=palette["DARK_SQ"]

# ── Auto-save ─────────────────────────────────────────────────────────
AUTOSAVE_FILE = Path(__file__).parent / "autosave.json"

def autosave_write(data: dict):
    try: AUTOSAVE_FILE.write_text(json.dumps(data, indent=2))
    except Exception: pass

def autosave_read() -> dict:
    try:
        if AUTOSAVE_FILE.exists():
            return json.loads(AUTOSAVE_FILE.read_text())
    except Exception: pass
    return {}

# ── Reusable board widget ────────────────────────────────────────────

class BoardWidget(tk.Canvas):
    SQ = 72   # square size — slightly larger for chess.com feel

    def __init__(self, master, on_move=None, **kwargs):
        size = self.SQ * 8
        super().__init__(master, width=size, height=size,
                         bg=BG, highlightthickness=2,
                         highlightbackground=BG3, **kwargs)
        self.board      = chess.Board()
        self.on_move    = on_move
        self.selected   = None
        self.last_move  = None
        self.highlights = set()   # legal move targets
        self.flipped    = False
        self._piece_font = ("Segoe UI Symbol", int(self.SQ * 0.58))
        # Arrow & highlight overlay (right-click drag = arrow, shift+click = highlight)
        self._arrows:          list  = []   # [(from_sq, to_sq, colour)]
        self._sq_highlights:   dict  = {}   # {sq: colour}
        self._arrow_start:     int   = -1
        self._arrow_start_xy:  tuple = (0, 0)
        self._dragging:        bool  = False
        self.bind("<Button-1>",         self._on_click)
        self.bind("<Button-3>",         self._on_rclick_down)
        self.bind("<B3-Motion>",        self._on_rclick_drag)
        self.bind("<ButtonRelease-3>",  self._on_rclick_up)
        self.bind("<Shift-Button-1>",   self._on_shift_click)
        self.bind("<Escape>",           lambda e: self._clear_overlays())
        self.draw()

    def set_board(self, board: chess.Board, last_move=None, animate=False):
        if animate and last_move and last_move in board.move_stack:
            self._animate_move(board, last_move)
        else:
            self.board     = board.copy()
            self.last_move = last_move
            self.selected  = None
            self.highlights = set()
            self.draw()

    def _animate_move(self, board: chess.Board, move: chess.Move, steps=8, ms=12):
        """Slide a piece from from_square to to_square over steps frames."""
        # Board state BEFORE the move (we walk back one move)
        b_before = board.copy()
        b_before.pop()
        piece = b_before.piece_at(move.from_square)
        if not piece:
            self.board = board.copy()
            self.last_move = move
            self.draw()
            return

        fx, fy = self._sq_to_xy(move.from_square)
        tx, ty = self._sq_to_xy(move.to_square)
        fx += self.SQ/2; fy += self.SQ/2
        tx += self.SQ/2; ty += self.SQ/2
        sym = PIECE_UNICODE.get((piece.piece_type, piece.color), "")
        fg  = "#FFFFFF" if piece.color == chess.WHITE else "#1A120B"

        def _frame(i):
            t = i / steps
            t = t * t * (3 - 2 * t)   # smoothstep
            cx = fx + (tx - fx) * t
            cy = fy + (ty - fy) * t
            # Draw the board without the moving piece
            b_mid = b_before.copy()
            self.board = b_mid
            self.last_move = None
            self.draw()
            # Draw the floating piece on top
            self.create_text(cx, cy, text=sym, font=self._piece_font, fill=fg)
            if i < steps:
                self.after(ms, lambda: _frame(i + 1))
            else:
                self.board     = board.copy()
                self.last_move = move
                self.selected  = None
                self.highlights = set()
                self.draw()

        _frame(0)

    def _sq_to_xy(self, sq: int):
        file = chess.square_file(sq)
        rank = chess.square_rank(sq)
        col, row = (7 - file, rank) if self.flipped else (file, 7 - rank)
        return col * self.SQ, row * self.SQ

    def _xy_to_sq(self, x, y):
        col, row = x // self.SQ, y // self.SQ
        file, rank = (7 - col, row) if self.flipped else (col, 7 - row)
        if 0 <= file <= 7 and 0 <= rank <= 7:
            return chess.square(file, rank)
        return None

    def draw(self):
        self.delete("all")
        sq = self.SQ

        # King-in-check square
        check_sq = None
        if self.board.is_check():
            king_sq = self.board.king(self.board.turn)
            check_sq = king_sq

        for rank in range(8):
            for file in range(8):
                s = chess.square(file, rank)
                x, y = self._sq_to_xy(s)
                is_light = (rank + file) % 2 == 1

                # Base square colour
                if s == check_sq:
                    col = CHECK_SQ
                elif s == self.selected:
                    col = SEL_SQ
                elif self.last_move and s == self.last_move.from_square:
                    col = LAST_FROM
                elif self.last_move and s == self.last_move.to_square:
                    col = LAST_TO
                else:
                    col = LIGHT_SQ if is_light else DARK_SQ

                self.create_rectangle(x, y, x + sq, y + sq, fill=col, outline="")

                # Legal-move indicator (chess.com dot style)
                if s in self.highlights:
                    if self.board.piece_at(s):
                        # Capture ring
                        m = 4
                        self.create_oval(x+m, y+m, x+sq-m, y+sq-m,
                                         outline="#888888" if is_light else "#555555",
                                         width=4, fill="")
                    else:
                        # Move dot
                        r = sq * 0.17
                        cx, cy = x + sq/2, y + sq/2
                        self.create_oval(cx-r, cy-r, cx+r, cy+r,
                                         fill="#BBBBBB" if is_light else "#999999",
                                         outline="")

                # Piece
                piece = self.board.piece_at(s)
                if piece:
                    sym = PIECE_UNICODE.get((piece.piece_type, piece.color), "")
                    # Subtle drop shadow
                    shade = "#555555" if is_light else "#555555"
                    self.create_text(x + sq//2 + 1, y + sq//2 + 2,
                                     text=sym, font=self._piece_font,
                                     fill="#444444")
                    fg = "#FFFFFF" if piece.color == chess.WHITE else "#1A120B"
                    self.create_text(x + sq//2, y + sq//2,
                                     text=sym, font=self._piece_font, fill=fg)

        # ── Arrow & square highlight overlay ────────────────────────
        # Drawn on top of pieces so they are always visible
        for sq, col in self._sq_highlights.items():
            x, y = self._sq_to_xy(sq)
            self.create_rectangle(x+2, y+2, x+self.SQ-2, y+self.SQ-2,
                                  outline=col, width=4, fill="")

        for from_sq, to_sq, col in self._arrows:
            self._draw_arrow(from_sq, to_sq, col)

        # Coordinate labels (inside the board, chess.com style)
        lf = ("Segoe UI", 7)
        files = "abcdefgh"
        for i in range(8):
            col_i = i if not self.flipped else 7 - i
            rank_i = i if not self.flipped else 7 - i
            file_lbl = files[col_i]
            rank_lbl = str(8 - rank_i)
            is_file_light = (0 + i) % 2 == 1
            is_rank_light = (i + 0) % 2 == 1
            # File label bottom-right of each bottom-row square
            fx = col_i * sq + sq - 7
            fy = 7 * sq + sq - 7
            self.create_text(fx, fy, text=files[i], font=lf, anchor="se",
                             fill=DARK_SQ if is_file_light else LIGHT_SQ)
            # Rank label top-left of each left-column square
            rx = 4
            ry = rank_i * sq + 5
            self.create_text(rx, ry, text=str(8 - rank_i if not self.flipped else rank_i + 1),
                             font=lf, anchor="nw",
                             fill=LIGHT_SQ if (rank_i % 2 == 0) else DARK_SQ)

    def _draw_arrow(self, from_sq: int, to_sq: int, colour: str):
        """Draw a chess.com style arrow between two squares."""
        sq = self.SQ
        fx, fy = self._sq_to_xy(from_sq)
        tx, ty = self._sq_to_xy(to_sq)
        fx += sq/2; fy += sq/2
        tx += sq/2; ty += sq/2
        import math
        dx, dy = tx - fx, ty - fy
        length  = math.hypot(dx, dy)
        if length < 1: return
        ux, uy  = dx/length, dy/length
        # Shorten end so arrowhead fits
        sx, sy  = fx + ux*sq*0.3, fy + uy*sq*0.3
        ex, ey  = tx - ux*sq*0.22, ty - uy*sq*0.22
        # Shaft
        self.create_line(sx, sy, ex, ey, fill=colour,
                         width=sq*0.18, capstyle="round")
        # Arrowhead (triangle)
        perp_x, perp_y = -uy * sq*0.18, ux * sq*0.18
        tip_x, tip_y   = tx - ux*sq*0.05, ty - uy*sq*0.05
        b1x, b1y = ex + perp_x, ey + perp_y
        b2x, b2y = ex - perp_x, ey - perp_y
        self.create_polygon(tip_x, tip_y, b1x, b1y, b2x, b2y,
                            fill=colour, outline="")

    def _on_rclick_down(self, event):
        sq = self._xy_to_sq(event.x, event.y)
        if sq is not None:
            self._arrow_start    = sq
            self._arrow_start_xy = (event.x, event.y)
            self._dragging       = False

    def _on_rclick_drag(self, event):
        dx = abs(event.x - self._arrow_start_xy[0])
        dy = abs(event.y - self._arrow_start_xy[1])
        if dx > 8 or dy > 8:
            self._dragging = True

    def _on_rclick_up(self, event):
        if self._arrow_start < 0:
            return
        to_sq = self._xy_to_sq(event.x, event.y)
        if self._dragging and to_sq is not None and to_sq != self._arrow_start:
            # Draw arrow
            colour = "#F6AB00"   # orange semi-transparent
            key    = (self._arrow_start, to_sq)
            # Toggle: remove if already there
            existing = [(f, t, c) for f, t, c in self._arrows
                        if f == self._arrow_start and t == to_sq]
            if existing:
                self._arrows = [a for a in self._arrows
                                if not (a[0]==self._arrow_start and a[1]==to_sq)]
            else:
                self._arrows.append((self._arrow_start, to_sq, colour))
        else:
            # Right-click without drag: clear all overlays
            self._clear_overlays()
        self._arrow_start = -1
        self._dragging    = False
        self.draw()

    def _on_shift_click(self, event):
        sq = self._xy_to_sq(event.x, event.y)
        if sq is None: return
        colours = ["#15781B", "#882020", "#e68f00", "#003088"]
        existing = self._sq_highlights.get(sq)
        # Cycle through colours or clear
        if existing is None:
            self._sq_highlights[sq] = colours[0]
        else:
            idx = colours.index(existing) if existing in colours else -1
            if idx >= len(colours) - 1:
                del self._sq_highlights[sq]
            else:
                self._sq_highlights[sq] = colours[idx + 1]
        self.draw()

    def _clear_overlays(self):
        self._arrows.clear()
        self._sq_highlights.clear()
        self.draw()

    def _on_click(self, event):
        sq = self._xy_to_sq(event.x, event.y)
        if sq is None:
            return
        if self.selected is None:
            piece = self.board.piece_at(sq)
            if piece and piece.color == self.board.turn:
                self.selected   = sq
                self.highlights = {m.to_square for m in self.board.legal_moves
                                   if m.from_square == sq}
                self.draw()
        elif sq == self.selected:
            # Click same piece again — deselect
            self.selected   = None
            self.highlights = set()
            self.draw()
            return
        else:
            move = chess.Move(self.selected, sq)
            if (self.board.piece_at(self.selected) and
                    self.board.piece_at(self.selected).piece_type == chess.PAWN and
                    chess.square_rank(sq) in (0, 7)):
                move = chess.Move(self.selected, sq, promotion=chess.QUEEN)
            if move in self.board.legal_moves:
                # Promotion: show picker (build move without promotion first to
                # check legality, then show picker)
                piece = self.board.piece_at(self.selected)
                if (piece and piece.piece_type == chess.PAWN and
                        chess.square_rank(sq) in (0, 7)):
                    dlg = PromotionDialog(self.winfo_toplevel(), self.board.turn)
                    self.winfo_toplevel().wait_window(dlg)
                    move = chess.Move(self.selected, sq,
                                      promotion=getattr(dlg,"choice",chess.QUEEN))
                    if move not in self.board.legal_moves:
                        self.selected = None; self.highlights = set()
                        self.draw(); return
                self.board.push(move)
                self.last_move  = move
                self.selected   = None
                self.highlights = set()
                self.draw()
                if self.on_move:
                    self.on_move(move)
            else:
                piece = self.board.piece_at(sq)
                if piece and piece.color == self.board.turn:
                    self.selected   = sq
                    self.highlights = {m.to_square for m in self.board.legal_moves
                                       if m.from_square == sq}
                else:
                    self.selected   = None
                    self.highlights = set()
                self.draw()


# ── Promotion dialog ─────────────────────────────────────────────────

class PromotionDialog(tk.Toplevel):
    """Modal popup to pick promotion piece. Returns result via .choice attribute."""
    PIECES = [
        (chess.QUEEN,  "♕", "♛", "Queen"),
        (chess.ROOK,   "♖", "♜", "Rook"),
        (chess.BISHOP, "♗", "♝", "Bishop"),
        (chess.KNIGHT, "♘", "♞", "Knight"),
    ]

    def __init__(self, master, color: chess.Color):
        super().__init__(master)
        self.choice = chess.QUEEN
        self.title("Promote pawn")
        self.configure(bg=BG2)
        self.resizable(False, False)
        self.grab_set()
        self.transient(master)

        tk.Label(self, text="Choose promotion piece",
                 bg=BG2, fg=FG, font=FONT_BOLD).pack(pady=(12, 6))

        row = tk.Frame(self, bg=BG2)
        row.pack(padx=16, pady=(0, 14))

        sym_idx = 0 if color == chess.WHITE else 1
        for pt, ws, bs, name in self.PIECES:
            sym = ws if color == chess.WHITE else bs
            col = tk.Frame(row, bg=BG3, relief="flat", bd=0, cursor="hand2")
            col.pack(side="left", padx=6, pady=4)
            tk.Label(col, text=sym, font=("Segoe UI Symbol", 32),
                     bg=BG3, fg=FG, padx=12, pady=8).pack()
            tk.Label(col, text=name, bg=BG3, fg=FG2,
                     font=FONT_SMALL).pack(pady=(0, 6))
            pt_val = pt
            col.bind("<Button-1>", lambda e, p=pt_val: self._pick(p))
            for w in col.winfo_children():
                w.bind("<Button-1>", lambda e, p=pt_val: self._pick(p))
            col.bind("<Enter>", lambda e, f=col: f.config(bg=ACCENT))
            col.bind("<Leave>", lambda e, f=col: f.config(bg=BG3))

        # Centre over parent
        self.update_idletasks()
        px = master.winfo_x() + (master.winfo_width()  - self.winfo_width())  // 2
        py = master.winfo_y() + (master.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{px}+{py}")

    def _pick(self, pt):
        self.choice = pt
        self.destroy()


# ── Captured pieces tray ──────────────────────────────────────────────

class CapturedTray(tk.Frame):
    """Shows captured pieces for one side, with material advantage delta."""

    ORDER = [chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN]
    VALUES = {chess.QUEEN:9, chess.ROOK:5, chess.BISHOP:3, chess.KNIGHT:3, chess.PAWN:1}
    SYM_W  = {chess.QUEEN:"♕", chess.ROOK:"♖", chess.BISHOP:"♗",
               chess.KNIGHT:"♘", chess.PAWN:"♙"}
    SYM_B  = {chess.QUEEN:"♛", chess.ROOK:"♜", chess.BISHOP:"♝",
               chess.KNIGHT:"♞", chess.PAWN:"♟"}

    def __init__(self, master, side: chess.Color, **kwargs):
        super().__init__(master, bg=BG, **kwargs)
        self.side = side
        self._lbl = tk.Label(self, text="", bg=BG, fg=FG2,
                             font=("Segoe UI Symbol", 11))
        self._lbl.pack(side="left", padx=4)
        self._adv = tk.Label(self, text="", bg=BG, fg=FG2,
                             font=("Segoe UI", 9))
        self._adv.pack(side="left")

    def update(self, board: chess.Board):
        captures = {pt: 0 for pt in self.ORDER}
        start = chess.Board()
        for pt in self.ORDER:
            had = len(start.pieces(pt, not self.side))
            now = len(board.pieces(pt, not self.side))
            captures[pt] = max(0, had - now)

        sym_map = self.SYM_W if self.side == chess.WHITE else self.SYM_B
        parts = []
        for pt in self.ORDER:
            if captures[pt]:
                parts.append(sym_map[pt] * captures[pt])
        self._lbl.config(text=" ".join(parts))

        # Material advantage
        my_mat  = sum(self.VALUES[pt] * len(board.pieces(pt, self.side))
                      for pt in self.ORDER)
        opp_mat = sum(self.VALUES[pt] * len(board.pieces(pt, not self.side))
                      for pt in self.ORDER)
        diff = my_mat - opp_mat
        self._adv.config(text=f"+{diff}" if diff > 0 else "",
                         fg=ACCENT if diff > 0 else FG2)


# ── Game clock ────────────────────────────────────────────────────────

class GameClock(tk.Frame):
    """Dual countdown chess clock. Call .start() / .stop() / .switch_turn()."""

    TIME_CONTROLS = {
        "Bullet  1+0":   (60,    0),
        "Bullet  2+1":   (120,   1),
        "Blitz   3+0":   (180,   0),
        "Blitz   3+2":   (180,   2),
        "Blitz   5+0":   (300,   0),
        "Blitz   5+3":   (300,   3),
        "Rapid  10+0":   (600,   0),
        "Rapid  10+5":   (600,   5),
        "Rapid  15+10":  (900,  10),
        "Classical 30+0":(1800,  0),
        "Unlimited":     (0,     0),
    }

    def __init__(self, master, on_flag=None, **kwargs):
        super().__init__(master, bg=BG2, **kwargs)
        self._on_flag  = on_flag
        self._white_t  = 0
        self._black_t  = 0
        self._inc      = 0
        self._active   = None   # chess.WHITE / chess.BLACK / None
        self._running  = False
        self._after_id = None
        self._build()

    def _build(self):
        def _clock_lbl(side_bg):
            f = tk.Frame(self, bg=side_bg, padx=8, pady=6)
            l = tk.Label(f, text="—:——", font=("Consolas", 18, "bold"),
                         bg=side_bg, fg=FG, width=6)
            l.pack()
            return f, l

        self._black_frame, self._black_lbl = _clock_lbl(BG3)
        self._black_frame.pack(fill="x")

        mid = tk.Frame(self, bg=BG2, height=2)
        mid.pack(fill="x")

        self._white_frame, self._white_lbl = _clock_lbl(BG3)
        self._white_frame.pack(fill="x")

    def configure_time(self, control_name: str):
        secs, inc = self.TIME_CONTROLS.get(control_name, (0, 0))
        self._white_t = secs * 10   # tenths of a second
        self._black_t = secs * 10
        self._inc     = inc * 10
        self._active  = None
        self._running = False
        self._refresh()

    def start(self, first_turn: chess.Color = chess.WHITE):
        if self._white_t == 0:  # unlimited
            return
        self._active  = first_turn
        self._running = True
        self._tick()

    def switch_turn(self, new_turn: chess.Color):
        if not self._running or self._white_t == 0:
            return
        # Add increment to the side that just moved
        just_moved = not new_turn
        if just_moved == chess.WHITE:
            self._white_t += self._inc
        else:
            self._black_t += self._inc
        self._active = new_turn
        self._refresh()

    def stop(self):
        self._running = False
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass

    def reset(self):
        self.stop()
        self._active = None

    def _tick(self):
        if not self._running:
            return
        if self._active == chess.WHITE:
            self._white_t = max(0, self._white_t - 1)
            if self._white_t == 0:
                self._running = False
                self._refresh()
                if self._on_flag:
                    self._on_flag(chess.WHITE)
                return
        else:
            self._black_t = max(0, self._black_t - 1)
            if self._black_t == 0:
                self._running = False
                self._refresh()
                if self._on_flag:
                    self._on_flag(chess.BLACK)
                return
        self._refresh()
        self._after_id = self.after(100, self._tick)

    def _fmt(self, tenths: int) -> str:
        if tenths == 0:
            return "∞"
        total_s = tenths // 10
        m, s = divmod(total_s, 60)
        return f"{m}:{s:02d}"

    def _refresh(self):
        wt = self._fmt(self._white_t)
        bt = self._fmt(self._black_t)
        # Highlight active clock
        w_active = self._active == chess.WHITE and self._running
        b_active = self._active == chess.BLACK and self._running
        # Low time warning
        w_fg = RED if self._white_t < 100 and self._white_t > 0 else FG
        b_fg = RED if self._black_t < 100 and self._black_t > 0 else FG
        w_bg = "#1e3a1e" if w_active else BG3
        b_bg = "#1e3a1e" if b_active else BG3
        self._white_frame.config(bg=w_bg)
        self._white_lbl.config(text=wt, bg=w_bg, fg=w_fg)
        self._black_frame.config(bg=b_bg)
        self._black_lbl.config(text=bt, bg=b_bg, fg=b_fg)


# ── Eval bar ────────────────────────────────────────────────────────

class EvalBar(tk.Canvas):
    def __init__(self, master, **kwargs):
        super().__init__(master, width=24, bg=BG, highlightthickness=0, **kwargs)
        self._score = 0.0
        self.bind("<Configure>", lambda e: self._draw())

    def set_score(self, score_float: float):
        self._score = max(-10, min(10, score_float))
        self._draw()

    def _draw(self):
        self.delete("all")
        h = self.winfo_height() or 576
        w = self.winfo_width()  or 20
        clamp   = max(-6, min(6, self._score))
        white_h = int(h/2 - clamp / 6 * h/2)
        white_h = max(0, min(h, white_h))

        # Black side
        self.create_rectangle(0, 0, w, white_h, fill="#1A1A1A", outline="")
        # White side
        self.create_rectangle(0, white_h, w, h, fill="#F0EDE8", outline="")

        # Thin divider line
        self.create_line(0, white_h, w, white_h, fill="#888888", width=1)

        # Score label
        if abs(self._score) >= 50:
            score_str = "M" + str(abs(int(self._score - 999 if self._score > 0 else self._score + 999)))
        else:
            score_str = f"{abs(self._score):.1f}"
        is_white_ahead = self._score >= 0
        label_y = white_h + 10 if white_h < h - 22 else white_h - 10
        lbl_fg  = "#CCCCCC" if white_h < h//2 else "#444444"
        self.create_text(w//2, label_y, text=score_str,
                         font=("Segoe UI", 7),
                         fill=lbl_fg, anchor="center")


# ── Thinking progress bar ────────────────────────────────────────────

class ThinkingBar(tk.Canvas):
    """
    Animated progress bar shown while the engine is thinking.
    Fills smoothly over `duration` seconds, shows percentage text.
    Call .start(duration) to begin, .stop() when engine responds.
    """
    H = 22   # height in pixels

    def __init__(self, master, **kwargs):
        super().__init__(master, height=self.H, bg=BG2,
                         highlightthickness=0, **kwargs)
        self._duration  = 1.0
        self._elapsed   = 0.0
        self._tick_ms   = 40        # update every 40ms = 25 fps
        self._running   = False
        self._after_id  = None
        self._pct       = 0
        self.bind("<Configure>", lambda e: self._draw())
        self._draw()                # initial empty state

    def start(self, duration: float = 1.0):
        self._duration = max(duration, 0.1)
        self._elapsed  = 0.0
        self._running  = True
        self._tick()

    def stop(self):
        self._running = False
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        self._pct = 100
        self._draw()
        # Fade back to empty after a brief moment
        self._after_id = self.after(600, self._reset)

    def _reset(self):
        self._pct = 0
        self._draw()

    def _tick(self):
        if not self._running:
            return
        self._elapsed += self._tick_ms / 1000.0
        # Ease-out: progress slows near 95% so it never "finishes" before engine
        raw  = min(self._elapsed / self._duration, 0.95)
        ease = 1 - (1 - raw) ** 2         # ease-out quad
        self._pct = int(ease * 100)
        self._draw()
        self._after_id = self.after(self._tick_ms, self._tick)

    def _draw(self):
        self.delete("all")
        w = self.winfo_width() or 200
        h = self.H
        pct = self._pct

        # Background track
        self.create_rectangle(0, 0, w, h, fill=BG3, outline="")

        if pct > 0:
            filled = int(w * pct / 100)
            # Gradient effect: 3 overlapping bands
            self.create_rectangle(0, 0, filled, h, fill="#1a4a7a", outline="")
            self.create_rectangle(0, 0, filled, h // 2, fill="#2d7abf", outline="")
            self.create_rectangle(0, 2, min(filled, filled - 4), h - 2,
                                  fill="#3a8fd4", outline="")

        # Percentage text
        if pct == 100:
            label = "✓  Ready"
            colour = "#a6e3a1"
        elif pct > 0:
            label = f"Thinking…  {pct}%"
            colour = "#cdd6f4"
        else:
            label = ""
            colour = MUTED

        if label:
            self.create_text(w // 2, h // 2, text=label,
                             font=("Segoe UI", 9, "bold"),
                             fill=colour, anchor="center")

        # Animated shimmer line when running
        if self._running and pct > 0:
            filled = int(w * pct / 100)
            self.create_line(filled - 2, 0, filled - 2, h,
                             fill="#89b4fa", width=2)


# ── Play tab ────────────────────────────────────────────────────────

class PlayTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._engine = None
        self._queue          = queue.Queue()
        self._engine_thinking = False
        self._game_pgn        = []
        self._last_move_time  = None
        self._think_started   = 0.0   # timestamp when engine thinking began
        self._build()
        _safe_after(self, 100, self._poll_queue)
        self.after(500, self._restore_autosave)
        self.after(1000, self._watchdog)

    def _build(self):
        # Top toolbar
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8, 0))

        tk.Label(toolbar, text="♟  Play vs Stockfish", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)

        for label, cmd in [("New Game", self._new_game),
                            ("Undo", self._undo),
                            ("Flip", self._flip)]:
            tk.Button(toolbar, text=label, command=cmd,
                      bg=BG3, fg=FG, font=FONT_SMALL,
                      relief="flat", padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)

        # Main area
        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=(0,8))

        # Eval bar
        self.eval_bar = EvalBar(main, height=576)
        self.eval_bar.pack(side="left", fill="y", padx=(0, 4))

        # Board column (opening label + captured trays + board)
        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")

        self.opening_var = tk.StringVar(value="")
        tk.Label(board_col, textvariable=self.opening_var,
                 bg=BG, fg=MUTED, font=("Segoe UI", 9, "italic"),
                 height=1).pack(anchor="w", padx=4)

        # Above board: Black's captures (White pieces lost) → side=chess.BLACK
        self.tray_black = CapturedTray(board_col, side=chess.BLACK)
        self.tray_black.pack(anchor="w", padx=4, pady=1)

        self.board_widget = BoardWidget(board_col, on_move=self._human_moved)
        self.board_widget.pack()

        # Below board: White's captures (Black pieces lost) → side=chess.WHITE
        self.tray_white = CapturedTray(board_col, side=chess.WHITE)
        self.tray_white.pack(anchor="w", padx=4, pady=1)

        # Right panel
        right = tk.Frame(main, bg=BG2, width=220)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        right.pack_propagate(False)

        # Engine controls
        ctrl = tk.LabelFrame(right, text="Engine", bg=BG2, fg=ACCENT,
                              font=FONT_SMALL, bd=1, relief="groove")
        ctrl.pack(fill="x", padx=8, pady=8)

        # Engine plays the opposite of player's default colour
        _default_eng_side = "white" if CFG.get("default_colour","white")=="black" else "black"
        self.engine_colour = tk.StringVar(value=_default_eng_side)
        tk.Label(ctrl, text="Engine plays:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=0, column=0, sticky="w", padx=6, pady=4)
        ttk.Combobox(ctrl, textvariable=self.engine_colour,
                     values=["white", "black", "none"], width=8,
                     state="readonly").grid(row=0, column=1, padx=6)

        # Difficulty / rating selector
        tk.Label(ctrl, text="Difficulty:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=1, column=0, sticky="w", padx=6, pady=4)
        self.difficulty_var = tk.StringVar(
            value=CFG.get("default_difficulty","Intermediate (~1700)"))
        self._difficulty_levels = {
            "Beginner    (~600)":   (1,  8),
            "Novice      (~800)":   (3,  9),
            "Club        (~1000)":  (5, 10),
            "Casual      (~1200)":  (7, 11),
            "Intermediate (~1700)": (11, 14),
            "Advanced    (~2000)":  (14, 17),
            "Expert      (~2200)":  (17, 19),
            "Master      (~2400)":  (19, 20),
            "Maximum      (2800+)": (20, 22),
        }
        diff_cb = ttk.Combobox(ctrl, textvariable=self.difficulty_var,
                     values=list(self._difficulty_levels.keys()),
                     width=18, state="readonly")
        diff_cb.grid(row=1, column=0, columnspan=2, padx=6, pady=2, sticky="ew")

        # Rating display label (updates when difficulty changes)
        self._rating_var = tk.StringVar(value="Skill 11  |  Depth 14")
        tk.Label(ctrl, textvariable=self._rating_var,
                 bg=BG2, fg=MUTED, font=("Segoe UI", 8)).grid(
            row=2, column=0, columnspan=2, padx=6, pady=(0,4))
        self.difficulty_var.trace_add("write", lambda *_: self._update_difficulty_label())

        tk.Label(ctrl, text="Engine:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=3, column=0, sticky="w", padx=6)
        self.engine_type_var = tk.StringVar(value="stockfish")
        engine_cb = ttk.Combobox(ctrl, textvariable=self.engine_type_var,
                     values=["stockfish", "lc0"], width=10, state="readonly")
        engine_cb.grid(row=3, column=1, padx=6, pady=2)
        tk.Label(ctrl, text="Stockfish=fast, Lc0=strategic", bg=BG2, fg=MUTED,
                 font=("Segoe UI", 8)).grid(row=4, column=0, columnspan=2, padx=6)

        self.depth_var = tk.IntVar(value=14)   # kept for eval/hint, overridden by difficulty

        tk.Button(ctrl, text="💡 Hint", command=self._hint,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").grid(row=5, column=0, padx=6, pady=6)
        tk.Button(ctrl, text="📊 Eval", command=self._eval,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").grid(row=5, column=1, padx=6, pady=6)

        # Status
        self.status_var = tk.StringVar(value="White to move")
        tk.Label(right, textvariable=self.status_var, bg=BG2, fg=YELLOW,
                 font=FONT_SMALL, wraplength=200).pack(padx=8, pady=(4,2))

        # Thinking progress bar
        self.thinking_bar = ThinkingBar(right)
        self.thinking_bar.pack(fill="x", padx=8, pady=(0, 4))

        # Eval label
        self.eval_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self.eval_var, bg=BG2, fg=GREEN,
                 font=FONT_MONO).pack(padx=8, pady=(0, 4))

        # Clock
        self.clock = GameClock(right, on_flag=self._on_flag)
        self.clock.pack(fill="x", padx=8, pady=(0,4))

        tc_frame = tk.Frame(right, bg=BG2)
        tc_frame.pack(fill="x", padx=8, pady=(0,4))
        tk.Label(tc_frame, text="Time:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(side="left")
        self.tc_var = tk.StringVar(value="Unlimited")
        ttk.Combobox(tc_frame, textvariable=self.tc_var,
                     values=list(GameClock.TIME_CONTROLS.keys()),
                     width=14, state="readonly").pack(side="left", padx=4)
        self.tc_var.trace_add("write", lambda *_: self.clock.configure_time(self.tc_var.get()))
        self.clock.configure_time("Unlimited")

        # Board theme
        th_frame = tk.Frame(right, bg=BG2)
        th_frame.pack(fill="x", padx=8, pady=(0,6))
        tk.Label(th_frame, text="Theme:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(side="left")
        self.theme_var = tk.StringVar(
            value=CFG.get("default_theme","Classic Green"))
        ttk.Combobox(th_frame, textvariable=self.theme_var,
                     values=list(BOARD_THEMES.keys()),
                     width=14, state="readonly").pack(side="left", padx=4)
        self.theme_var.trace_add("write", lambda *_: self._apply_theme())

        # Move list + PGN export
        ml_hdr = tk.Frame(right, bg=BG2)
        ml_hdr.pack(fill="x", padx=8, pady=(4,0))
        tk.Label(ml_hdr, text="Move List", bg=BG2, fg=ACCENT,
                 font=FONT_SMALL).pack(side="left")
        tk.Button(ml_hdr, text="Export PGN", command=self._export_pgn,
                  bg=BG3, fg=FG2, font=FONT_SMALL, relief="flat",
                  padx=6, cursor="hand2").pack(side="right")

        self.move_list = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG, font=FONT_MONO,
            height=10, state="disabled", relief="flat"
        )
        self.move_list.pack(fill="both", expand=True, padx=8, pady=4)

    def _autosave_game(self):
        """Save current game state to autosave.json."""
        if not hasattr(self, "board_widget"): return
        b = self.board_widget.board
        moves = [m.uci() for m in b.move_stack]
        autosave_write({
            "tab": "play",
            "moves": moves,
            "opening": self.opening_var.get() if hasattr(self,"opening_var") else "",
            "ts": _time.time(),
        })

    def _restore_autosave(self):
        """Restore last game on startup if recent enough (<6 hours)."""
        data = autosave_read()
        if not data.get("moves"):
            return
        if _time.time() - data.get("ts", 0) > 21600:
            return
        try:
            b = chess.Board()
            for uci in data["moves"]:
                b.push(chess.Move.from_uci(uci))
            lm = b.peek() if b.move_stack else None
            self.board_widget.set_board(b, lm)
            if hasattr(self,"opening_var"):
                self.opening_var.set(data.get("opening",""))
            self._update_move_list()
            self._update_trays()
            self.status_var.set("Last session restored — or press New Game to start fresh")
        except Exception:
            pass

    def _watchdog(self):
        """If engine has been thinking for >8s, assume it stalled — reset and retry."""
        if self._engine_thinking and self._think_started:
            elapsed = _time.time() - self._think_started
            if elapsed > 8.0:
                self._engine_thinking = False
                self.thinking_bar.stop()
                self.status_var.set("Engine took too long — retrying…")
                self._think_started = 0.0
                # Retry after a short pause
                self.after(400, self._maybe_engine_move)
        self.after(1000, self._watchdog)

    def _new_game(self):
        self._last_move_time  = _time.time()
        self._engine_thinking = False        # reset stale think flag
        self._think_started   = 0.0
        self.board_widget._move_times = []
        colour = chess.WHITE if CFG.get("default_colour","white") == "white" else chess.BLACK
        self.board_widget.flipped = (colour == chess.BLACK)
        self.board_widget.set_board(chess.Board())
        self.eval_bar.set_score(0)
        self.eval_var.set("")
        self.opening_var.set("")
        self.status_var.set("White to move")
        self._game_pgn = []
        self.clock.reset()
        self.clock.configure_time(self.tc_var.get())
        self._update_move_list()
        self._update_trays()
        self._maybe_engine_move()

    def _apply_theme(self):
        name = self.theme_var.get()
        light, dark = BOARD_THEMES.get(name, ("#EEEED2","#769656"))
        global LIGHT_SQ, DARK_SQ
        LIGHT_SQ = light
        DARK_SQ  = dark
        self.board_widget.draw()

    def _on_flag(self, colour):
        side = "White" if colour == chess.WHITE else "Black"
        self.status_var.set(f"{side} ran out of time!")
        messagebox.showinfo("Time's up!", f"{side} ran out of time!")

    def _export_pgn(self):
        b = self.board_widget.board
        tmp = chess.Board()
        lines = []
        for i, mv in enumerate(b.move_stack):
            if i % 2 == 0:
                lines.append(f"{i//2+1}.")
            lines.append(tmp.san(mv))
            tmp.push(mv)
        pgn_str = " ".join(lines)
        path = filedialog.asksaveasfilename(
            defaultextension=".pgn",
            filetypes=[("PGN files","*.pgn"),("All","*.*")],
            initialfile="game.pgn")
        if path:
            with open(path, 'w') as f:
                f.write('[Event "Chess Training System"]\n')
                f.write('[White "Player"]\n[Black "Engine"]\n\n')
                f.write(pgn_str + '\n')
            self.status_var.set(f"Saved: {Path(path).name}")

    def _update_trays(self):
        b = self.board_widget.board
        if hasattr(self, "tray_white"):
            self.tray_white.update(b)
        if hasattr(self, "tray_black"):
            self.tray_black.update(b)

    def _update_opening(self):
        name = get_opening_name(self.board_widget.board)
        self.opening_var.set(name)

    def _flip(self):
        self.board_widget.flipped = not self.board_widget.flipped
        self.board_widget.draw()

    def _undo(self):
        b = self.board_widget.board
        # Undo both player + engine move if engine plays, else just one
        eng_col = self.engine_colour.get() if hasattr(self, "engine_colour") else "none"
        pops = 2 if (eng_col != "none" and len(b.move_stack) >= 2) else 1
        for _ in range(min(pops, len(b.move_stack))):
            b.pop()
        self.board_widget.last_move = b.peek() if b.move_stack else None
        self._engine_thinking = False    # cancel any pending engine move
        self.board_widget.draw()
        self._update_move_list()
        self._update_trays()
        self._update_opening()
        side = "White" if b.turn == chess.WHITE else "Black"
        self.status_var.set(f"{side} to move")

    def _human_moved(self, move: chess.Move):
        # Track time spent on this move
        now = _time.time()
        if hasattr(self, "_last_move_time") and self._last_move_time:
            elapsed = round(now - self._last_move_time, 1)
            self.board_widget._move_times.append(elapsed)
            if elapsed > 30:
                self._status_var_time = f"⏱ {elapsed}s — long think"
            elif elapsed < 3:
                self._status_var_time = f"⏱ {elapsed}s — quick"
            else:
                self._status_var_time = f"⏱ {elapsed}s"
        self._last_move_time = now
        # Sounds — detect move type for correct sound
        b  = self.board_widget.board
        mv = b.peek() if b.move_stack else None
        if b.is_checkmate():
            sound_end()
        elif b.is_check():
            sound_check()
        elif mv and b.is_capture(mv):
            sound_capture()
        else:
            try:
                tmp = b.copy(); tmp.pop()
                if mv and tmp.is_castling(mv):    sound_castle()
                elif mv and mv.promotion:         sound_promote()
                else:                             sound_move()
            except Exception:
                sound_move()
        # Clock
        if hasattr(self, "clock"):
            self.clock.switch_turn(b.turn)
            if len(b.move_stack) == 1:
                self.clock.start(chess.WHITE)
        self._update_status()
        self._update_move_list()
        self._update_trays()
        self._update_opening()
        self._autosave_game()
        self._maybe_engine_move()

    def _update_status(self):
        b = self.board_widget.board
        if b.is_checkmate():
            winner = "Black" if b.turn == chess.WHITE else "White"
            self.status_var.set(f"Checkmate — {winner} wins!")
            self.after(600, lambda: self._show_summary("win" if winner=="White" else "loss"))
        elif b.is_stalemate():
            self.status_var.set("Stalemate — draw!")
            self.after(600, lambda: self._show_summary("draw"))
        elif b.is_check():
            self.status_var.set(f"{'White' if b.turn==chess.WHITE else 'Black'} is in check!")
        else:
            self.status_var.set(f"{'White' if b.turn==chess.WHITE else 'Black'} to move")

    def _show_summary(self, result: str):
        """Show session summary dialog after game ends (Stockfish analysis)."""
        b   = self.board_widget.board
        opening = self.opening_var.get() if hasattr(self, "opening_var") else ""
        summary = {
            "accuracy":    0,
            "avg_cpl":     0,
            "blunders":    0,
            "mistakes":    0,
            "inaccuracies":0,
            "moves":       len(b.move_stack),
            "result":      result,
            "opening":     opening,
            "worst_move_san": "",
            "worst_cpl":   0,
        }
        # Try quick engine analysis in background
        threading.Thread(target=self._analyse_for_summary,
                         args=(b.copy(), result, opening), daemon=True).start()

    def _analyse_for_summary(self, board, result, opening):
        try:
            from engine import StockfishEngine
            from classifier import annotate_game
            import chess.pgn, io as _io
            # Reconstruct game
            game = chess.pgn.Game()
            node = game
            b2   = chess.Board()
            for mv in board.move_stack:
                node = node.add_variation(mv)
                b2.push(mv)
            path = CFG.get("stockfish_path","").strip() or "stockfish"
            with StockfishEngine(path=path) as eng:
                anns = annotate_game(game, eng, depth=12)
            from features import build_session_summary, StatsDB, GameResult
            import datetime as _dt
            summary = build_session_summary(board, anns, result, opening)
            # Record to stats
            db = StatsDB.load()
            db.record(GameResult(
                date=summary.get("date",""),
                accuracy=summary.get("accuracy",0),
                avg_cpl=summary.get("avg_cpl",0),
                blunders=summary.get("blunders",0),
                mistakes=summary.get("mistakes",0),
                inaccuracies=summary.get("inaccuracies",0),
                moves=summary.get("moves",0),
                result=result,
                opening=opening,
            ))
            # Record blunders for SRS
            from features import MistakeDB
            mdb = MistakeDB()
            for ann in anns:
                if ann.quality.value in ("blunder","mistake"):
                    best = ann.eval_before.best_move or ""
                    if best:
                        mdb.add_mistake(ann.eval_before.fen, ann.move_uci,
                                        best, ann.quality.value, opening)
            self.after(0, lambda s=summary: SessionSummaryDialog(self.winfo_toplevel(), s))
        except Exception as ex:
            # Show minimal summary without engine analysis
            summary = {"accuracy":0,"avg_cpl":0,"blunders":0,"mistakes":0,
                       "inaccuracies":0,"moves":len(board.move_stack),
                       "result":result,"opening":opening}
            self.after(0, lambda s=summary: SessionSummaryDialog(self.winfo_toplevel(), s))

    def _update_move_list(self):
        """Rebuild move list. Uses cached last length to skip re-rendering unchanged moves."""
        b = self.board_widget.board
        n = len(b.move_stack)
        cached_n = getattr(self, "_move_list_n", 0)

        if n == 0:
            # Full clear
            self.move_list.config(state="normal")
            self.move_list.delete("1.0","end")
            self.move_list.config(state="disabled")
            self._move_list_n = 0
            return

        if n < cached_n:
            # Undo — rebuild from scratch (rare, acceptable)
            cached_n = 0

        # Replay only the new moves from cached_n onward
        tmp = chess.Board()
        for mv in list(b.move_stack)[:cached_n]:
            tmp.push(mv)

        new_tokens = []
        for i, mv in enumerate(list(b.move_stack)[cached_n:], cached_n):
            if i % 2 == 0:
                new_tokens.append(f"{i//2+1}.")
            try:
                new_tokens.append(tmp.san(mv))
            except Exception:
                new_tokens.append(mv.uci())
            tmp.push(mv)

        if new_tokens:
            self.move_list.config(state="normal")
            if cached_n == 0:
                self.move_list.delete("1.0","end")
            prefix = " " if cached_n > 0 else ""
            self.move_list.insert("end", prefix + " ".join(new_tokens))
            self.move_list.config(state="disabled")
            self.move_list.see("end")

        self._move_list_n = n

    def _maybe_engine_move(self):
        b = self.board_widget.board
        if b.is_game_over() or self._engine_thinking:
            return
        eng_col = self.engine_colour.get()
        if eng_col == "none":
            return
        target_col = chess.WHITE if eng_col == "white" else chess.BLACK
        if b.turn == target_col:
            self._engine_thinking = True
            self._think_started   = _time.time()
            self.status_var.set("Engine thinking…")
            self.thinking_bar.start(duration=1.0)
            threading.Thread(target=self._engine_think, daemon=True).start()

    def _update_difficulty_label(self):
        if not hasattr(self, "difficulty_var"): return
        key = self.difficulty_var.get()
        if hasattr(self, "_difficulty_levels") and key in self._difficulty_levels:
            skill, depth = self._difficulty_levels[key]
            if hasattr(self, "_rating_var"):
                self._rating_var.set(f"Skill level {skill}  |  Depth {depth}")

    def _get_skill_depth(self):
        """Return (skill_level, depth) for the current difficulty setting."""
        key = self.difficulty_var.get() if hasattr(self, "difficulty_var") else ""
        if hasattr(self, "_difficulty_levels") and key in self._difficulty_levels:
            return self._difficulty_levels[key]
        return (20, self.depth_var.get())   # fallback: max skill

    def _get_engine(self):
        from engine import StockfishEngine, Lc0Engine
        t = self.engine_type_var.get() if hasattr(self, "engine_type_var") else "stockfish"
        if t == "lc0":
            path = CFG.get("lc0_path") or "lc0"
            weights = CFG.get("lc0_weights") or ""
            return Lc0Engine(path=path, weights=weights)
        else:
            path = CFG.get("stockfish_path","").strip() or "stockfish"
            return StockfishEngine(path=path)

    def _engine_think(self):
        try:
            from engine import StockfishEngine, Lc0Engine
            skill, depth = self._get_skill_depth()
            b = self.board_widget.board.copy()
            t = self.engine_type_var.get() if hasattr(self, "engine_type_var") else "stockfish"
            if t == "lc0":
                with self._get_engine() as eng:
                    move  = eng.best_move(b, time_limit=1.0)
                    evals = eng.analyse(b, depth=depth)
            else:
                path = CFG.get("stockfish_path","").strip() or "stockfish"
                eng  = StockfishEngine(path=path)
                eng.open()
                try:
                    eng._engine.configure({"Skill Level": skill})
                except Exception:
                    pass
                move  = eng.best_move(b, time_limit=1.0)
                evals = eng.analyse(b, depth=depth)
                try: eng.close()
                except Exception: pass
            self._queue.put(("engine_move", move, evals[0].score_float))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _hint(self):
        self.status_var.set("Calculating hint…")
        threading.Thread(target=self._do_hint, daemon=True).start()

    def _do_hint(self):
        try:
            b = self.board_widget.board.copy()
            with self._get_engine() as eng:
                move = eng.best_move(b, time_limit=1.0)
            self._queue.put(("hint", move))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _eval(self):
        self.status_var.set("Evaluating…")
        threading.Thread(target=self._do_eval, daemon=True).start()

    def _do_eval(self):
        try:
            b = self.board_widget.board.copy()
            with self._get_engine() as eng:
                evals = eng.analyse(b, depth=self.depth_var.get())
            self._queue.put(("eval_result", evals[0]))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _poll_queue(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                kind = msg[0]
                if kind == "engine_move":
                    _, move, score = msg
                    b = self.board_widget.board
                    if move in b.legal_moves:
                        is_cap = b.is_capture(move)
                        b.push(move)
                        # Animate then update
                        self.board_widget.set_board(b, move, animate=True)
                        self.after(130, lambda sc=score, cap=is_cap, bd=b.copy(), mv=move: (
                            self.eval_bar.set_score(sc),
                            self.eval_var.set(f"Eval: {sc:+.2f}"),
                            self._update_status(),
                            self._update_move_list(),
                            self._update_trays(),
                            self._update_opening(),
                            self._autosave_game(),
                            self.clock.switch_turn(bd.turn),
                            sound_capture() if cap else
                            sound_check() if bd.is_check() else
                            sound_move(),
                        ))
                    self._engine_thinking = False
                    self.thinking_bar.stop()
                elif kind == "hint":
                    _, move = msg
                    b = self.board_widget.board
                    san = b.san(move)
                    self.status_var.set(f"💡 Hint: {san}")
                elif kind == "eval_result":
                    _, ev = msg
                    self.eval_bar.set_score(ev.score_float)
                    self.eval_var.set(f"Eval: {ev.score_float:+.2f}  best: {ev.best_move}")
                    self._update_status()
                elif kind == "error":
                    err = msg[1]
                    self._engine_thinking = False
                    self.thinking_bar.stop()
                    self.status_var.set("Engine error — check Settings (⚙)")
                    # Friendly message for file-not-found
                    if "cannot find the file" in err or "No such file" in err or "WinError 2" in err:
                        if messagebox.askyesno(
                            "Engine Not Found",
                            "Could not launch the chess engine.\n\n"
                            "Would you like to set the path to stockfish.exe now?",
                            icon="warning"
                        ):
                            SettingsDialog(self.winfo_toplevel())
                    else:
                        messagebox.showerror("Engine Error", err)
        except queue.Empty:
            pass
        _safe_after(self, 100, self._poll_queue)


# ── Analyse tab ─────────────────────────────────────────────────────

class AnalyseTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._annotations = []
        self._queue = queue.Queue()
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8, 0))
        tk.Label(toolbar, text="🔍  Game Analyser", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Load PGN", command=self._load,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=8, pady=6)

        self._voice_on = False
        self._voice_btn = tk.Button(
            toolbar, text="🔇 Voice OFF", command=self._toggle_voice,
            bg=BG3, fg=MUTED, font=FONT_SMALL, relief="flat",
            padx=10, cursor="hand2"
        )
        self._voice_btn.pack(side="right", padx=4, pady=6)

        self.depth_var = tk.IntVar(value=18)
        tk.Scale(toolbar, from_=8, to=24, orient="horizontal",
                 variable=self.depth_var, bg=BG2, fg=FG,
                 highlightthickness=0, troughcolor=BG3,
                 label="Depth", length=120).pack(side="right")

        paned = tk.PanedWindow(self, orient="horizontal", bg=BG, sashwidth=4)
        paned.pack(fill="both", expand=True, padx=8, pady=8)

        # Left: board + eval bar
        left = tk.Frame(paned, bg=BG)
        paned.add(left, width=600)
        self.eval_bar = EvalBar(left, height=560)
        self.eval_bar.pack(side="left", fill="y", padx=(0, 4))
        self.board_widget = BoardWidget(left)
        self.board_widget.pack(side="left")

        # Right: move list
        right = tk.Frame(paned, bg=BG2)
        paned.add(right)

        tk.Label(right, text="Move Annotations", bg=BG2, fg=ACCENT,
                 font=FONT_BOLD).pack(padx=8, pady=(8, 4))

        # Summary labels
        self.summary_frame = tk.Frame(right, bg=BG2)
        self.summary_frame.pack(fill="x", padx=8)

        cols = ("Move", "Quality", "CPL", "Eval")
        self.tree = ttk.Treeview(right, columns=cols, show="headings", height=28)
        for col in cols:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=70 if col != "Move" else 90, anchor="center")
        self.tree.pack(fill="both", expand=True, padx=8, pady=4)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        sb = ttk.Scrollbar(right, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscroll=sb.set)
        sb.pack(side="right", fill="y")

        self.status_var = tk.StringVar(value="Load a PGN to begin")
        tk.Label(self, textvariable=self.status_var, bg=BG, fg=MUTED,
                 font=FONT_SMALL).pack(pady=2)

        # Coach commentary text strip
        self.commentary_var = tk.StringVar(value="")
        self._commentary_label = tk.Label(
            self, textvariable=self.commentary_var,
            bg="#1a2a1a", fg="#a6e3a1", font=("Segoe UI", 10, "italic"),
            wraplength=900, justify="left", anchor="w", padx=12
        )
        self._commentary_label.pack(fill="x", padx=8, pady=(0,4))

        # Treeview tag colours
        for q, colour in QUALITY_COLOUR.items():
            self.tree.tag_configure(q, foreground=colour)

    def _toggle_voice(self):
        self._voice_on = not self._voice_on
        if self._voice_on:
            self._voice_btn.config(text="🔊 Voice ON",  bg="#1e3a1e", fg=GREEN)
            self.commentary_var.set("🎙  Click any move to hear Coach Arthur's commentary...")
        else:
            self._voice_btn.config(text="🔇 Voice OFF", bg=BG3,     fg=MUTED)
            self.commentary_var.set("")
            get_voice_coach().stop()

    def _load(self):
        path = filedialog.askopenfilename(filetypes=[("PGN files", "*.pgn"), ("All", "*.*")])
        if not path:
            return
        try:
            text = Path(path).read_text()
        except Exception as e:
            messagebox.showerror("Error", str(e)); return
        game = chess.pgn.read_game(io.StringIO(text))
        if not game:
            messagebox.showerror("Error", "Could not parse PGN"); return

        self.tree.delete(*self.tree.get_children())
        self._annotations = []
        self.status_var.set("Analysing… (this may take a while)")
        threading.Thread(target=self._analyse, args=(game,), daemon=True).start()

    def _analyse(self, game):
        try:
            from engine import StockfishEngine
            from classifier import annotate_game, summarise
            with StockfishEngine() as eng:
                anns = annotate_game(game, eng, depth=self.depth_var.get())
            summary = summarise(anns)
            self._queue.put(("done", anns, summary))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _poll(self):
        try:
            msg = self._queue.get_nowait()
            if msg[0] == "done":
                _, anns, summary = msg
                self._annotations = anns
                self._populate(anns, summary)
            elif msg[0] == "error":
                messagebox.showerror("Error", msg[1])
                self.status_var.set("Error during analysis.")
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _populate(self, anns, summary):
        self.tree.delete(*self.tree.get_children())
        for ann in anns:
            label = f"{ann.move_number}{'.' if ann.colour=='white' else '…'}{ann.move_san}"
            icon  = QUALITY_ICON.get(ann.quality.value, "")
            q_str = f"{icon} {ann.quality.value}"
            cpl   = f"{ann.centipawn_loss:.0f}" if ann.centipawn_loss > 0 else "-"
            ev    = f"{ann.eval_after.score_float:+.2f}"
            self.tree.insert("", "end", values=(label, q_str, cpl, ev),
                             tags=(ann.quality.value,))

        # Summary
        for w in self.summary_frame.winfo_children():
            w.destroy()
        for side in ("white", "black"):
            s = summary.get(side, {}); 
            if not s: continue
            fg = "#ffffff" if side == "white" else "#aaaaaa"
            tk.Label(self.summary_frame,
                     text=f"{side.upper()}  Accuracy: {s['accuracy_pct']}%  "
                          f"Avg CPL: {s['avg_cpl']}",
                     bg=BG2, fg=fg, font=FONT_SMALL).pack(anchor="w")
        self.status_var.set(f"Analysis complete — {len(anns)} moves")

    def _on_select(self, _):
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        if idx >= len(self._annotations):
            return
        ann = self._annotations[idx]
        b   = chess.Board(ann.eval_after.fen)
        self.board_widget.set_board(b, chess.Move.from_uci(ann.move_uci))
        self.eval_bar.set_score(ann.eval_after.score_float)

        # Voice commentary if enabled
        if getattr(self, "_voice_on", False):
            board_before = chess.Board(ann.eval_before.fen)
            move = chess.Move.from_uci(ann.move_uci)
            coach = get_voice_coach()
            coach.comment_on_move(
                board_before, move, ann.quality.value,
                ann.eval_before, ann.eval_after,
                on_text=lambda txt: self.after(0, lambda: self._show_commentary(txt)),
            )

    def _show_commentary(self, text: str):
        self.commentary_var.set(f"🎙  {text}")


# ── Drill tab ────────────────────────────────────────────────────────

class DrillTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._trainer  = None
        self._line     = None
        self._line_idx = 0
        self._correct = self._incorrect = 0
        self._board    = chess.Board()
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8, 0))
        tk.Label(toolbar, text="📚  Opening Trainer", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)

        tk.Button(toolbar, text="New Line", command=self._next_line,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Load Repertoire", command=self._load_rep,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)

        # Colour select
        self.colour_var = tk.StringVar(value="white")
        for c in ("white", "black"):
            tk.Radiobutton(toolbar, text=c.capitalize(), variable=self.colour_var,
                           value=c, bg=BG2, fg=FG, selectcolor=BG3,
                           font=FONT_SMALL).pack(side="right", padx=4)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        self.board_widget = BoardWidget(main, on_move=self._player_moved)
        self.board_widget.pack(side="left")

        right = tk.Frame(main, bg=BG2, width=260)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        right.pack_propagate(False)

        self.opening_label = tk.Label(right, text="Select a colour and press New Line",
                                      bg=BG2, fg=ACCENT, font=FONT_BOLD,
                                      wraplength=240)
        self.opening_label.pack(padx=8, pady=12)

        self.feedback_label = tk.Label(right, text="", bg=BG2, fg=FG,
                                       font=FONT_SMALL, wraplength=240)
        self.feedback_label.pack(padx=8, pady=4)

        # Score
        score_frame = tk.Frame(right, bg=BG3)
        score_frame.pack(fill="x", padx=8, pady=8)
        self.score_var = tk.StringVar(value="✓ 0   ✗ 0   0%")
        tk.Label(score_frame, textvariable=self.score_var, bg=BG3,
                 fg=FG, font=FONT_BOLD).pack(pady=6)

        # Move history in this line
        tk.Label(right, text="Line Moves", bg=BG2, fg=MUTED, font=FONT_SMALL).pack(anchor="w", padx=8)
        self.line_moves_text = scrolledtext.ScrolledText(right, bg=BG3, fg=FG,
                                                          font=FONT_MONO, height=12,
                                                          state="disabled", relief="flat")
        self.line_moves_text.pack(fill="both", expand=True, padx=8, pady=4)

    def _load_rep(self):
        path = filedialog.askopenfilename(filetypes=[("PGN", "*.pgn"), ("All", "*.*")])
        if not path:
            return
        from opening_trainer import OpeningTrainer
        colour = chess.WHITE if self.colour_var.get() == "white" else chess.BLACK
        self._trainer = OpeningTrainer(colour=colour)
        self._trainer.load_pgn_repertoire(path)
        messagebox.showinfo("Loaded", f"{len(self._trainer.lines)} lines loaded.")

    def _ensure_trainer(self):
        if not self._trainer:
            from opening_trainer import OpeningTrainer
            colour = chess.WHITE if self.colour_var.get() == "white" else chess.BLACK
            self._trainer = OpeningTrainer(colour=colour)
        else:
            colour = chess.WHITE if self.colour_var.get() == "white" else chess.BLACK
            self._trainer.colour = colour

    def _next_line(self):
        self._ensure_trainer()
        import random as _rnd
        self._line     = _rnd.choice(self._trainer.lines)
        self._line_idx = 0
        self._board    = chess.Board()
        colour = chess.WHITE if self.colour_var.get() == "white" else chess.BLACK
        self.board_widget.flipped = (colour == chess.BLACK)
        self.board_widget.set_board(self._board)
        self.opening_label.config(
            text=f"{self._line.name}  [{self._line.eco}]\n"
                 f"You play {'White' if colour==chess.WHITE else 'Black'}")
        self.feedback_label.config(text="", fg=FG)
        self._update_line_moves()
        self._auto_play_opponent()

    def _auto_play_opponent(self):
        if not self._line:
            return
        colour = chess.WHITE if self.colour_var.get() == "white" else chess.BLACK
        while (self._line_idx < len(self._line.moves) and
               self._board.turn != colour):
            uci  = self._line.moves[self._line_idx]
            move = chess.Move.from_uci(uci)
            if move in self._board.legal_moves:
                self._board.push(move)
                self._line_idx += 1
                self.board_widget.set_board(self._board, move)
            else:
                break

    def _player_moved(self, move: chess.Move):
        if not self._line or self._line_idx >= len(self._line.moves):
            return
        expected = chess.Move.from_uci(self._line.moves[self._line_idx])
        if move == expected:
            self._board.push(move)   # keep self._board in sync
            self._correct   += 1
            self._line_idx  += 1
            self.feedback_label.config(text="✓ Correct!", fg=GREEN)
            self._update_score()
            self._update_line_moves()
            if self._line_idx >= len(self._line.moves):
                self.feedback_label.config(text="✓ Line complete! Press New Line for another.", fg=GREEN)
                return
            self.after(400, self._auto_play_opponent)
        else:
            self._incorrect += 1
            # Compute SAN from the pre-move board (self._board not yet updated)
            try:
                expected_san = self._board.san(expected)
            except Exception:
                expected_san = self._line.moves[self._line_idx]
            self.feedback_label.config(
                text=f"✗ Expected: {expected_san} — try again", fg=RED)
            # Revert widget to current board (don't pop self._board)
            self.board_widget.set_board(self._board)
            self._update_score()

    def _update_score(self):
        total = self._correct + self._incorrect
        acc   = int(100 * self._correct / total) if total else 0
        self.score_var.set(f"✓ {self._correct}   ✗ {self._incorrect}   {acc}%")

    def _update_line_moves(self):
        if not self._line:
            return
        tmp = chess.Board()
        tokens = []
        for i, uci in enumerate(self._line.moves):
            mv = chess.Move.from_uci(uci)
            if i % 2 == 0:
                tokens.append(f"{i//2+1}.")
            tokens.append(tmp.san(mv))
            tmp.push(mv)
        self.line_moves_text.config(state="normal")
        self.line_moves_text.delete("1.0", "end")
        self.line_moves_text.insert("end", " ".join(tokens))
        self.line_moves_text.config(state="disabled")


# ── Predict tab ──────────────────────────────────────────────────────

class PredictTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._queue = queue.Queue()
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        tk.Label(self, text="🎯  Blunder Risk Predictor", font=FONT_LG,
                 bg=BG, fg=FG).pack(padx=16, pady=(12, 4), anchor="w")

        form = tk.Frame(self, bg=BG2)
        form.pack(fill="x", padx=8, pady=4)

        tk.Label(form, text="FEN:", bg=BG2, fg=FG, font=FONT_SMALL).grid(
            row=0, column=0, padx=8, pady=8, sticky="e")
        self.fen_var = tk.StringVar(value=chess.STARTING_FEN)
        tk.Entry(form, textvariable=self.fen_var, bg=BG3, fg=FG,
                 font=FONT_MONO, width=58, relief="flat",
                 insertbackground=FG).grid(row=0, column=1, padx=4)

        tk.Label(form, text="Model:", bg=BG2, fg=FG, font=FONT_SMALL).grid(
            row=1, column=0, padx=8, pady=4, sticky="e")
        self.model_var = tk.StringVar(value="blunder_model.pt")
        tk.Entry(form, textvariable=self.model_var, bg=BG3, fg=FG,
                 font=FONT_MONO, width=40, relief="flat",
                 insertbackground=FG).grid(row=1, column=1, sticky="w", padx=4)
        tk.Button(form, text="Browse", command=self._browse,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  cursor="hand2").grid(row=1, column=2, padx=4)

        tk.Button(form, text="Predict", command=self._predict,
                  bg=ACCENT, fg=BG, font=FONT_BOLD, relief="flat",
                  padx=16, cursor="hand2").grid(row=2, column=1, sticky="w",
                                                 padx=4, pady=8)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=4)

        self.board_widget = BoardWidget(main)
        self.board_widget.pack(side="left")

        result_frame = tk.Frame(main, bg=BG2, width=300)
        result_frame.pack(side="left", fill="both", expand=True, padx=(12, 0))

        tk.Label(result_frame, text="Result", bg=BG2, fg=ACCENT,
                 font=FONT_BOLD).pack(padx=8, pady=(12, 4))

        self.prob_canvas = tk.Canvas(result_frame, width=260, height=30,
                                     bg=BG3, highlightthickness=0)
        self.prob_canvas.pack(padx=8, pady=4)

        self.prob_label = tk.Label(result_frame, text="—", bg=BG2, fg=FG,
                                   font=FONT_LG)
        self.prob_label.pack(pady=4)

        self.verdict_label = tk.Label(result_frame, text="Enter a FEN and press Predict",
                                      bg=BG2, fg=MUTED, font=FONT_SMALL,
                                      wraplength=260)
        self.verdict_label.pack(pady=4, padx=8)

        self.status_var = tk.StringVar(value="")
        tk.Label(self, textvariable=self.status_var, bg=BG, fg=MUTED,
                 font=FONT_SMALL).pack(pady=4)

    def _browse(self):
        path = filedialog.askopenfilename(filetypes=[("PT model", "*.pt"), ("All", "*.*")])
        if path:
            self.model_var.set(path)

    def _predict(self):
        fen = self.fen_var.get().strip()
        try:
            board = chess.Board(fen)
        except Exception:
            messagebox.showerror("Invalid FEN", "Please enter a valid FEN string."); return
        self.board_widget.set_board(board)
        self.status_var.set("Running model…")
        threading.Thread(target=self._run_model, args=(board,), daemon=True).start()

    def _run_model(self, board):
        try:
            from blunder_model import BlunderPredictor
            p = BlunderPredictor()
            p.load(self.model_var.get())
            prob = p.predict(board)
            self._queue.put(("result", prob))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _poll(self):
        try:
            msg = self._queue.get_nowait()
            if msg[0] == "result":
                prob = msg[1]
                self._show_result(prob)
            elif msg[0] == "error":
                self.status_var.set(f"Error: {msg[1]}")
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _show_result(self, prob: float):
        pct = int(prob * 100)
        colour = RED if prob > 0.6 else YELLOW if prob > 0.35 else GREEN
        # Bar
        w = 260
        filled = int(prob * w)
        self.prob_canvas.delete("all")
        self.prob_canvas.create_rectangle(0, 0, w, 30, fill=BG3, outline="")
        self.prob_canvas.create_rectangle(0, 0, filled, 30, fill=colour, outline="")
        self.prob_canvas.create_text(w//2, 15, text=f"{pct}%",
                                     font=("Segoe UI", 10, "bold"), fill=BG)
        self.prob_label.config(text=f"Blunder probability: {pct}%", fg=colour)
        verdict = ("⚠  High blunder risk — slow down and calculate!"
                   if prob > 0.6 else
                   "⚡ Moderate complexity — think carefully."
                   if prob > 0.35 else
                   "✓  Position looks manageable.")
        self.verdict_label.config(text=verdict, fg=colour)
        self.status_var.set("Prediction complete.")



# ── Settings dialog ──────────────────────────────────────────────────

class SettingsDialog(tk.Toplevel):
    """Modal settings dialog — Engine & Voice on tab 1, Defaults on tab 2."""

    def __init__(self, master, on_save=None):
        super().__init__(master)
        self.title("Settings")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.grab_set()
        self.on_save = on_save
        self._build()
        self.update_idletasks()
        px = master.winfo_x() + (master.winfo_width()  - self.winfo_width())  // 2
        py = master.winfo_y() + (master.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{px}+{py}")

    # ── Helpers ──────────────────────────────────────────────────────

    def _lbl(self, parent, text, row, col=0, w=18):
        tk.Label(parent, text=text, bg=BG2, fg=FG,
                 font=FONT_SMALL, width=w, anchor="e").grid(
            row=row, column=col, padx=(12,4), pady=6, sticky="e")

    def _entry(self, parent, var, row, show=None):
        e = tk.Entry(parent, textvariable=var, bg=BG3, fg=FG,
                     font=("Consolas", 9), width=38, relief="flat",
                     insertbackground=FG, show=show or "")
        e.grid(row=row, column=1, padx=4, pady=6, sticky="ew")
        return e

    def _combo(self, parent, var, values, row, width=22):
        cb = ttk.Combobox(parent, textvariable=var, values=values,
                          width=width, state="readonly")
        cb.grid(row=row, column=1, padx=4, pady=6, sticky="w")
        return cb

    def _browse_btn(self, parent, cmd, row):
        tk.Button(parent, text="Browse…", command=cmd,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=6, cursor="hand2").grid(
            row=row, column=2, padx=(4,12), pady=6)

    def _sep(self, parent, row):
        tk.Frame(parent, bg=BG3, height=1).grid(
            row=row, column=0, columnspan=3, sticky="ew",
            padx=12, pady=(8,4))

    # ── Build ────────────────────────────────────────────────────────

    def _build(self):
        # Header
        hdr = tk.Frame(self, bg=BG2)
        hdr.pack(fill="x")
        tk.Label(hdr, text="⚙  Settings",
                 font=FONT_LG, bg=BG2, fg=FG).pack(
            padx=16, pady=(12,4), anchor="w")

        # Notebook
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=4)

        tab1 = tk.Frame(nb, bg=BG2)
        tab2 = tk.Frame(nb, bg=BG2)
        nb.add(tab1, text="  Engine & Voice  ")
        nb.add(tab2, text="  Defaults  ")

        self._build_engine_tab(tab1)
        self._build_defaults_tab(tab2)

        # Buttons
        btn_frame = tk.Frame(self, bg=BG)
        btn_frame.pack(fill="x", padx=8, pady=(4,10))
        tk.Button(btn_frame, text="Save", command=self._save,
                  bg=ACCENT, fg=BG, font=FONT_BOLD, relief="flat",
                  padx=24, pady=5, cursor="hand2").pack(side="right", padx=8)
        tk.Button(btn_frame, text="Cancel", command=self.destroy,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=12, pady=5, cursor="hand2").pack(side="right", padx=4)

    def _build_engine_tab(self, parent):
        parent.columnconfigure(1, weight=1)

        # StringVars — declared once here
        self.sf_var  = tk.StringVar(value=CFG.get("stockfish_path",""))
        self.lc0_var = tk.StringVar(value=CFG.get("lc0_path",""))
        self.wt_var  = tk.StringVar(value=CFG.get("lc0_weights",""))
        self.api_var = tk.StringVar(value=CFG.get("anthropic_api_key",""))

        from voice_coach import VOICES, DEFAULT_VOICE
        self.voice_var = tk.StringVar(value=CFG.get("voice_key", DEFAULT_VOICE))

        # Row 0 — section label
        tk.Label(parent, text="Engine Paths", bg=BG2, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).grid(
            row=0, column=0, columnspan=3, padx=14, pady=(12,4), sticky="w")

        # Rows 1-3 — engine paths
        self._lbl(parent, "Stockfish (.exe):", 1)
        self._entry(parent, self.sf_var, 1)
        self._browse_btn(parent, self._browse_sf, 1)

        self._lbl(parent, "Lc0 (.exe):", 2)
        self._entry(parent, self.lc0_var, 2)
        self._browse_btn(parent, self._browse_lc0, 2)

        self._lbl(parent, "Lc0 Weights (.gz):", 3)
        self._entry(parent, self.wt_var, 3)
        self._browse_btn(parent, self._browse_wt, 3)

        # Row 4 — Anthropic key
        self._sep(parent, 4)
        tk.Label(parent, text="AI Commentary", bg=BG2, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).grid(
            row=5, column=0, columnspan=3, padx=14, pady=(0,4), sticky="w")

        self._lbl(parent, "Anthropic API key:", 6)
        self._entry(parent, self.api_var, 6, show="*")
        tk.Label(parent, text="Optional — for AI coaching",
                 bg=BG2, fg=MUTED, font=("Segoe UI", 8)).grid(
            row=6, column=2, padx=(4,12))

        # Row 7 — Voice
        self._sep(parent, 7)
        tk.Label(parent, text="Voice", bg=BG2, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).grid(
            row=8, column=0, columnspan=3, padx=14, pady=(0,4), sticky="w")

        self._lbl(parent, "Coach voice:", 9)
        self._combo(parent, self.voice_var,
                    list(VOICES.keys()), 9, width=32)
        tk.Button(parent, text="▶ Test", command=self._test_voice,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=6, cursor="hand2").grid(
            row=9, column=2, padx=(4,12), pady=6)

        tk.Label(parent,
                 text="Requires:  pip install edge-tts pygame",
                 bg=BG2, fg=MUTED, font=("Segoe UI", 8)).grid(
            row=10, column=0, columnspan=3, padx=14, pady=(0,8), sticky="w")

        tk.Label(parent,
                 text="Tip: stockfish.exe is usually in C:\\engines\\stockfish\\",
                 bg=BG2, fg=MUTED, font=("Segoe UI", 8)).grid(
            row=11, column=0, columnspan=3, padx=14, pady=(0,12), sticky="w")

    def _build_defaults_tab(self, parent):
        parent.columnconfigure(1, weight=1)

        # StringVars for defaults
        diff_values = [
            "Beginner    (~600)",
            "Novice      (~800)",
            "Club        (~1000)",
            "Casual      (~1200)",
            "Intermediate (~1700)",
            "Advanced    (~2000)",
            "Expert      (~2200)",
            "Master      (~2400)",
            "Maximum      (2800+)",
        ]

        self.def_diff_var  = tk.StringVar(
            value=CFG.get("default_difficulty","Intermediate (~1700)"))
        self.def_colour_var = tk.StringVar(
            value=CFG.get("default_colour","white"))
        self.def_theme_var  = tk.StringVar(
            value=CFG.get("default_theme","Classic Green"))
        self.def_tc_var     = tk.StringVar(
            value=CFG.get("default_time_ctrl","Unlimited"))
        self.def_voice_var  = tk.BooleanVar(
            value=CFG.get("voice_enabled", True))

        # Section: Play
        tk.Label(parent, text="Play Tab", bg=BG2, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).grid(
            row=0, column=0, columnspan=3, padx=14, pady=(12,4), sticky="w")

        self._lbl(parent, "Difficulty:", 1)
        self._combo(parent, self.def_diff_var, diff_values, 1, width=24)

        self._lbl(parent, "You play as:", 2)
        self._combo(parent, self.def_colour_var, ["white","black","random"], 2, width=10)

        self._lbl(parent, "Board theme:", 3)
        self._combo(parent, self.def_theme_var,
                    list(BOARD_THEMES.keys()), 3, width=18)

        self._lbl(parent, "Time control:", 4)
        self._combo(parent, self.def_tc_var,
                    list(GameClock.TIME_CONTROLS.keys()), 4, width=18)

        # Section: Voice
        self._sep(parent, 5)
        tk.Label(parent, text="Voice & Coach", bg=BG2, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).grid(
            row=6, column=0, columnspan=3, padx=14, pady=(0,4), sticky="w")

        self._lbl(parent, "Voice by default:", 7)
        tk.Checkbutton(parent, text="Voice on when a new game starts",
                       variable=self.def_voice_var,
                       bg=BG2, fg=FG, selectcolor=BG3,
                       activebackground=BG2, font=FONT_SMALL).grid(
            row=7, column=1, padx=4, pady=6, sticky="w")

        # Note
        tk.Label(parent,
                 text="These settings apply when you open a new game.\n"
                      "Save and reopen a tab for changes to take effect.",
                 bg=BG2, fg=MUTED, font=("Segoe UI", 8),
                 justify="left").grid(
            row=8, column=0, columnspan=3, padx=14, pady=(8,12), sticky="w")

    # ── Browse ───────────────────────────────────────────────────────

    def _browse(self, var, title):
        path = filedialog.askopenfilename(
            title=title,
            filetypes=[("Executable","*.exe"),("All files","*.*")])
        if path:
            var.set(path)

    def _browse_sf(self):  self._browse(self.sf_var,  "Select stockfish.exe")
    def _browse_lc0(self): self._browse(self.lc0_var, "Select lc0.exe")
    def _browse_wt(self):
        path = filedialog.askopenfilename(
            title="Select Lc0 weights file",
            filetypes=[("Weights","*.pb.gz *.pb"),("All files","*.*")])
        if path:
            self.wt_var.set(path)

    def _test_voice(self):
        from voice_coach import VoiceCoach
        try:
            coach = VoiceCoach(voice_key=self.voice_var.get(),
                               api_key=self.api_var.get().strip())
            coach.speak("Hello — I am your chess coach. Good to meet you.")
        except Exception as e:
            messagebox.showerror("Voice error", str(e))

    # ── Save ─────────────────────────────────────────────────────────

    def _save(self):
        CFG["stockfish_path"]    = self.sf_var.get().strip()
        CFG["lc0_path"]          = self.lc0_var.get().strip()
        CFG["lc0_weights"]       = self.wt_var.get().strip()
        CFG["anthropic_api_key"] = self.api_var.get().strip()
        CFG["voice_key"]         = self.voice_var.get()
        CFG["default_difficulty"]= self.def_diff_var.get()
        CFG["default_colour"]    = self.def_colour_var.get()
        CFG["default_theme"]     = self.def_theme_var.get()
        CFG["default_time_ctrl"] = self.def_tc_var.get()
        CFG["voice_enabled"]     = bool(self.def_voice_var.get())
        # Apply engine paths immediately
        if CFG["stockfish_path"]:
            os.environ["STOCKFISH_PATH"] = CFG["stockfish_path"]
        if CFG["lc0_path"]:
            os.environ["LC0_PATH"] = CFG["lc0_path"]
        if CFG["lc0_weights"]:
            os.environ["LC0_WEIGHTS"] = CFG["lc0_weights"]
        # Reset voice coach so new voice/key loads on next use
        global _VOICE_COACH
        _VOICE_COACH = None
        save_config(CFG)
        if self.on_save:
            self.on_save()
        self.destroy()


# ── Coach Tab ────────────────────────────────────────────────────────

class CoachTab(ttk.Frame):
    """
    Play against an AI coach that speaks after every move.
    - Player makes moves on the board
    - Coach (Stockfish with capped skill) responds
    - After BOTH moves, Coach Arthur speaks commentary via voice
    - Text of commentary shown in a panel below the board
    """

    SKILL_LEVELS = {
        "Beginner    (~600)":    1,
        "Novice      (~800)":    3,
        "Club        (~1000)":   5,
        "Casual      (~1200)":   7,
        "Intermediate (~1700)":  11,
        "Advanced    (~2000)":   14,
        "Expert      (~2200)":   17,
        "Master      (~2400)":   19,
        "Maximum      (2800+)":  20,
    }

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._queue           = queue.Queue()
        self._engine_thinking = False
        self._board           = chess.Board()
        self._last_move       = None
        self._player_colour   = chess.WHITE
        self._move_count      = 0
        self._persistent_eng    = None
        self._engine_lock       = threading.Lock()
        self._pre_eval          = None
        self._think_started_c   = 0.0
        self._commentary_running = False
        self._build()
        _safe_after(self, 100, self._poll)

    def _build(self):
        # ── Toolbar ──────────────────────────────────────────────────
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8, 0))
        tk.Label(toolbar, text="🎓  Coach Mode", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)

        for label, cmd in [("New Game", self._new_game),
                            ("Undo",     self._undo),
                            ("Flip",     self._flip)]:
            tk.Button(toolbar, text=label, command=cmd,
                      bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                      padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)

        # ── Main area ────────────────────────────────────────────────
        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        # Eval bar
        self.eval_bar = EvalBar(main, height=560)
        self.eval_bar.pack(side="left", fill="y", padx=(0, 6))

        # Board — moves disabled until Start New Game is pressed
        self.board_widget = BoardWidget(main, on_move=None)
        self.board_widget.pack(side="left")

        # Right panel
        right = tk.Frame(main, bg=BG2, width=240)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        right.pack_propagate(False)

        # Coach avatar area
        avatar = tk.Frame(right, bg="#1a2a1a", relief="groove", bd=1)
        avatar.pack(fill="x", padx=8, pady=(8, 4))
        tk.Label(avatar, text="♟", font=("Segoe UI", 32),
                 bg="#1a2a1a", fg="#a6e3a1").pack(side="left", padx=10, pady=8)
        info = tk.Frame(avatar, bg="#1a2a1a")
        info.pack(side="left", fill="both", expand=True)
        tk.Label(info, text="Coach Arthur", font=FONT_BOLD,
                 bg="#1a2a1a", fg="#a6e3a1").pack(anchor="w")
        tk.Label(info, text="40 years of teaching experience",
                 font=FONT_SMALL, bg="#1a2a1a", fg=MUTED).pack(anchor="w")

        # Coach settings
        ctrl = tk.LabelFrame(right, text="Settings", bg=BG2, fg=ACCENT,
                              font=FONT_SMALL, bd=1, relief="groove")
        ctrl.pack(fill="x", padx=8, pady=4)

        tk.Label(ctrl, text="You play:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=0, column=0, sticky="w", padx=6, pady=4)
        self.colour_var = tk.StringVar(
            value=CFG.get("default_colour","white"))
        ttk.Combobox(ctrl, textvariable=self.colour_var,
                     values=["white", "black", "random"], width=10,
                     state="readonly").grid(row=0, column=1, padx=6)

        tk.Label(ctrl, text="Difficulty:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=1, column=0, sticky="w", padx=6)
        _coach_diff = CFG.get("coach_difficulty",
                             CFG.get("default_difficulty","Intermediate (~1700)"))
        # Ensure the stored value is in the list; fall back if not
        if _coach_diff not in self.SKILL_LEVELS:
            _coach_diff = "Intermediate (~1700)"
        self.skill_var = tk.StringVar(value=_coach_diff)
        ttk.Combobox(ctrl, textvariable=self.skill_var,
                     values=list(self.SKILL_LEVELS.keys()), width=18,
                     state="readonly").grid(row=1, column=1, padx=6, pady=4)

        # Voice toggle
        self._voice_on = True
        self._voice_btn = tk.Button(
            ctrl, text="🔊 Voice ON", command=self._toggle_voice,
            bg="#1e3a1e", fg=GREEN, font=FONT_SMALL, relief="flat",
            padx=8, cursor="hand2"
        )
        self._voice_btn.grid(row=2, column=0, columnspan=2, padx=6, pady=6)

        tk.Button(ctrl, text="▶  Start New Game", command=self._new_game,
                  bg=ACCENT, fg=BG, font=FONT_BOLD, relief="flat",
                  padx=8, cursor="hand2").grid(row=3, column=0, columnspan=2,
                                               padx=6, pady=(0,8))

        # Status
        self.status_var = tk.StringVar(value="Press Start New Game to begin")
        tk.Label(right, textvariable=self.status_var, bg=BG2, fg=YELLOW,
                 font=FONT_SMALL, wraplength=220).pack(padx=8, pady=(4, 2))

        # Thinking bar
        self.thinking_bar = ThinkingBar(right)
        self.thinking_bar.pack(fill="x", padx=8, pady=(0, 4))

        # Eval
        self.eval_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self.eval_var, bg=BG2, fg=GREEN,
                 font=FONT_MONO).pack(padx=8)

        # Commentary bubble
        bubble_frame = tk.Frame(right, bg="#1a2a1a", relief="groove", bd=1)
        bubble_frame.pack(fill="both", expand=True, padx=8, pady=8)
        tk.Label(bubble_frame, text="Coach says:", bg="#1a2a1a", fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(6,2))
        self.commentary_text = scrolledtext.ScrolledText(
            bubble_frame, bg="#0d1a0d", fg="#a6e3a1",
            font=("Segoe UI", 10, "italic"), height=8,
            wrap="word", relief="flat", state="disabled"
        )
        self.commentary_text.pack(fill="both", expand=True, padx=8, pady=(0,8))

    # ── Game control ─────────────────────────────────────────────────

    def _new_game(self):
        # Close old persistent engine if open
        if self._persistent_eng:
            try: self._persistent_eng.close()
            except Exception: pass
            self._persistent_eng = None
        self._board         = chess.Board()
        self._last_move     = None
        self._move_count    = 0
        self._pre_eval      = None
        _col = self.colour_var.get()
        if _col == "random":
            import random as _rnd
            _col = _rnd.choice(["white","black"])
        self._player_colour = chess.WHITE if _col == "white" else chess.BLACK
        # Open fresh persistent engine
        self._persistent_eng = None
        sf_path = CFG.get("stockfish_path","").strip()
        if not sf_path:
            self.status_var.set(
                "⚠  Stockfish path not set — click ⚙ Settings to browse to stockfish.exe")
            return
        try:
            from engine import StockfishEngine
            skill = self.SKILL_LEVELS.get(self.skill_var.get(), 11)
            eng   = StockfishEngine(path=sf_path)
            eng.open()
            try: eng._engine.configure({"Skill Level": skill})
            except Exception: pass
            self._persistent_eng = eng
        except Exception as _e:
            self.status_var.set(
                f"⚠  Could not open engine: {str(_e)[:60]}  — check ⚙ Settings")
            return
        self.board_widget.flipped  = (self._player_colour == chess.BLACK)
        self.board_widget.on_move  = self._player_moved   # enable moves now
        self.board_widget.set_board(self._board)
        self.eval_bar.set_score(0)
        self.eval_var.set("")
        self.status_var.set("Your move!" if self._player_colour == chess.WHITE
                            else "Coach is thinking…")
        # Persist selected settings
        CFG["coach_difficulty"] = self.skill_var.get()
        CFG["default_colour"]   = self.colour_var.get() if self.colour_var.get() != "random" else CFG.get("default_colour","white")
        save_config(CFG)
        self._set_commentary("Welcome! Let's play. I'll guide you through the game. "
                             "Make your first move whenever you're ready.")
        if self._voice_on:
            get_voice_coach().speak(
                "Welcome! I am Coach Arthur. Let us have a good game. "
                "I will share my thoughts after each move."
            )
        # If player is Black, coach moves first
        if self._player_colour == chess.BLACK:
            self.after(600, self._coach_move)

    def _flip(self):
        self.board_widget.flipped = not self.board_widget.flipped
        self.board_widget.draw()

    def _undo(self):
        if len(self._board.move_stack) >= 2:
            self._board.pop(); self._board.pop()
        elif self._board.move_stack:
            self._board.pop()
        lm = self._board.peek() if self._board.move_stack else None
        self.board_widget.set_board(self._board, lm)
        self._update_status()

    def _toggle_voice(self):
        self._voice_on = not self._voice_on
        if self._voice_on:
            self._voice_btn.config(text="🔊 Voice ON",  bg="#1e3a1e", fg=GREEN)
            get_voice_coach().enabled = True
        else:
            self._voice_btn.config(text="🔇 Voice OFF", bg=BG3,     fg=MUTED)
            get_voice_coach().enabled = False
            get_voice_coach().stop()

    # ── Move handling ─────────────────────────────────────────────────

    def _player_moved(self, move: chess.Move):
        """Called by BoardWidget after player makes a legal move."""
        if self._engine_thinking:
            return  # ignore clicks while coach is thinking
        self._move_count += 1
        board_before = self._board.copy()   # snapshot BEFORE push — for commentary
        self._board.push(move)              # ← keep self._board in sync with widget
        # Evaluate and comment in background — skip if already running
        if not getattr(self, "_commentary_running", False):
            self._commentary_running = True
            threading.Thread(
                target=self._evaluate_and_comment,
                args=(board_before, move, False),
                daemon=True
            ).start()
        # Trigger coach response
        if not self._board.is_game_over():
            self._engine_thinking  = True
            self._think_started_c  = _time.time()
            self.status_var.set("Coach is thinking…")
            self.thinking_bar.start(1.0)
            threading.Thread(target=self._coach_think, daemon=True).start()
        else:
            self._update_status()

    def _coach_think(self):
        """
        Fast coach move. Holds _engine_lock so no other thread can
        touch the persistent engine at the same time.
        """
        try:
            b = self._board.copy()
            with self._engine_lock:
                eng = self._persistent_eng
                if eng is None:
                    from engine import StockfishEngine
                    skill = self.SKILL_LEVELS.get(self.skill_var.get(), 11)
                    path  = CFG.get("stockfish_path","").strip() or "stockfish"
                    eng   = StockfishEngine(path=path)
                    eng.open()
                    try: eng._engine.configure({"Skill Level": skill})
                    except Exception: pass
                move  = eng.best_move(b, time_limit=0.8)
                evals = eng.analyse(b, depth=8)
            score = evals[0].score_float if evals else 0.0
            self._queue.put(("coach_move", move, score, b.copy()))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _pre_evaluate(self, board: chess.Board):
        """Evaluate position while player is thinking. Uses lock."""
        try:
            with self._engine_lock:
                eng = self._persistent_eng
                if eng:
                    ev = eng.analyse(board, depth=6)[0]
                    self._pre_eval = ev
        except Exception:
            pass

    def _coach_move(self):
        """Force coach to move (used when player is Black and game starts)."""
        if self._engine_thinking:
            return
        self._engine_thinking  = True
        self._think_started_c  = _time.time()
        self.status_var.set("Coach is thinking…")
        self.thinking_bar.start(1.0)
        threading.Thread(target=self._coach_think, daemon=True).start()

    def _evaluate_and_comment(self, board_before, move, is_coach_move):
        """
        Fast async commentary.
        Step 1: Immediately show fallback text (zero delay).
        Step 2: In background, do shallow analysis and update with better comment + voice.
        """
        # ── Immediate fallback (no engine needed) ────────────────────
        from voice_coach import _pick_fallback
        from classifier import classify_move
        instant_quality = "good" if not is_coach_move else "best"
        instant_text    = _pick_fallback(board_before, move, instant_quality,
                                          is_coach_move, "")
        self.after(0, lambda t=instant_text: self._set_commentary(t))

        # ── Background: own engine, no contention with persistent one ──
        def _bg():
            try:
                from engine import StockfishEngine
                from classifier import _cpl, classify_move as _classify
                path = CFG.get("stockfish_path","").strip()
                if not path:
                    raise RuntimeError("Stockfish path not configured")
                # Own engine — completely independent, no lock needed
                own_eng = StockfishEngine(path=path)
                own_eng.open()
                try:
                    ev_before = own_eng.analyse(board_before, depth=6)[0]
                    board_after = board_before.copy()
                    board_after.push(move)
                    ev_after = own_eng.analyse(board_after, depth=6)[0]
                finally:
                    own_eng.close()
                # Cache for next move
                self._pre_eval = ev_after
                cpl     = _cpl(ev_before, ev_after, board_before.turn)
                quality = _classify(max(0, cpl), False).value
                coach   = get_voice_coach()
                coach.comment_on_move(
                    board_before, move, quality, ev_before, ev_after,
                    is_coach_move=is_coach_move,
                    on_text=lambda txt: self.after(0, lambda t=txt: self._set_commentary(t)),
                )
            except Exception:
                if getattr(self, "_voice_on", False):
                    try: get_voice_coach().speak(instant_text)
                    except Exception: pass
            finally:
                self._commentary_running = False

        threading.Thread(target=_bg, daemon=True).start()

    def _set_commentary(self, text: str):
        self.commentary_text.config(state="normal")
        self.commentary_text.insert("end", text + "\n\n")
        self.commentary_text.see("end")
        self.commentary_text.config(state="disabled")

    def _update_status(self):
        b = self._board
        if b.is_checkmate():
            winner = "Black" if b.turn == chess.WHITE else "White"
            self.status_var.set(f"Checkmate — {winner} wins!")
        elif b.is_stalemate():
            self.status_var.set("Stalemate — draw!")
        elif b.is_check():
            side = "White" if b.turn == chess.WHITE else "Black"
            self.status_var.set(f"{side} is in check!")
        else:
            if b.turn == self._player_colour:
                self.status_var.set("Your move!")
            else:
                self.status_var.set("Coach is thinking…")

    # ── Queue poll ───────────────────────────────────────────────────

    def _poll(self):
        # Watchdog: if engine thinking for >8s, reset and retry
        if self._engine_thinking and hasattr(self,'_think_started_c'):
            if _time.time() - self._think_started_c > 8.0:
                self._engine_thinking  = False
                self._think_started_c  = 0.0
                self.thinking_bar.stop()
                self.status_var.set("Engine took too long — retrying…")
                self.after(400, lambda: threading.Thread(
                    target=self._coach_think, daemon=True).start())
        try:
            while True:
                msg  = self._queue.get_nowait()
                kind = msg[0]

                if kind == "coach_move":
                    _, move, score, board_before = msg
                    if move and move in self._board.legal_moves:
                        self._board.push(move)
                        self.board_widget.set_board(self._board, move, animate=True)
                        self.eval_bar.set_score(score)
                        self.eval_var.set(f"Eval: {score:+.2f}")
                        self._last_move = move
                        # Comment on coach's move asynchronously (non-blocking)
                        threading.Thread(
                            target=self._evaluate_and_comment,
                            args=(board_before, move, True),
                            daemon=True
                        ).start()
                        # Pre-evaluate the new position while player thinks
                        threading.Thread(
                            target=self._pre_evaluate,
                            args=(self._board.copy(),),
                            daemon=True
                        ).start()
                    self._engine_thinking = False
                    self.thinking_bar.stop()
                    self._update_status()

                elif kind == "error":
                    self._engine_thinking = False
                    self.thinking_bar.stop()
                    err = str(msg[1]) if len(msg) > 1 else ""
                    if "stockfish" in err.lower() or "FileNotFoundError" in err or "No such" in err:
                        self.status_var.set(
                            "Stockfish not found — click ⚙ Settings and browse to stockfish.exe")
                    else:
                        self.status_var.set(f"Engine error: {err[:60]}")

        except queue.Empty:
            pass
        _safe_after(self, 100, self._poll)

# ── Main application ─────────────────────────────────────────────────

class ChessApp(tk.Tk):
    NAV_GROUPS = [
        ("PLAY",    [("♟","Play","PlayTab"),("🎓","Coach","CoachTab"),
                     ("🏆","Tournament","TournamentTab"),("📖","Opening Drill","OpeningPracticeTab"),
                     ("🤖","Engine vs Engine","SelfPlayTab")]),
        ("TRAIN",   [("♞","Puzzles","PuzzleTab"),("♔","Endgame","EndgameTab"),
                     ("🔁","Repetition","SpacedRepTab"),("🧩","My Puzzles","MyPuzzlesTab"),
                     ("📚","Drill","DrillTab")]),
        ("ANALYSE", [("🔍","Analyse","AnalyseTab"),("✍","Annotate","AnnotationTab"),
                     ("🌡","Heatmap","HeatmapTab"),("🎯","Predict","PredictTab"),
                     ("📊","Opening Explorer","OpeningExplorerTab"),
                     ("⚡","Tablebase","TablebaseTab")]),
        ("LIBRARY", [("📖","Database","DatabaseTab"),("📋","Repertoire","RepertoireTab"),
                     ("🌐","Lichess","LichessTab"),("♟","Chess.com","ChesscomTab")]),
        ("ME",      [("👤","Profile","ProfileTab"),("📊","Stats","StatsTab"),
                     ("📝","Review","PostGameReviewTab"),("📖","Lessons","LessonTab"),
                     ("🔬","Patterns","PatternTab"),("📈","Opening Prep","OpeningPrepTab"),
                     ("🎙","Speech","SpeechTab"),("🎲","Position Editor","PositionEditorTab")]),
    ]

    def __init__(self):
        super().__init__()
        self.title("Chess Training System")
        self.configure(bg=BG)
        self.geometry("1280x820")
        self.minsize(1024,700)
        self._active_tab  = None
        self._tab_frames  = {}
        self._nav_btns    = {}
        self._apply_styles()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _apply_styles(self):
        s = ttk.Style(self); s.theme_use("clam")
        s.configure("Dark.TFrame", background=BG)
        s.configure("Treeview", background=BG2, foreground=FG,
                    fieldbackground=BG2, rowheight=24, font=FONT_SMALL)
        s.configure("Treeview.Heading", background=BG3, foreground=FG2,
                    font=("Segoe UI",9), relief="flat")
        s.map("Treeview", background=[("selected","#4A7C3F")],
              foreground=[("selected","#FFFFFF")])
        s.configure("TCombobox", fieldbackground=BG3, background=BG3,
                    foreground=FG, selectbackground=BG3, selectforeground=FG,
                    arrowcolor=FG2)
        s.configure("TScrollbar", background=BG3, troughcolor=BG2,
                    bordercolor=BG, arrowcolor=FG2)

    def _build(self):
        # ── Top bar ─────────────────────────────────────────────────
        topbar = tk.Frame(self, bg="#1A1816", height=44)
        topbar.pack(fill="x", side="top")
        topbar.pack_propagate(False)
        tk.Label(topbar, text="  ♟  Chess Training",
                 font=("Segoe UI",13), bg="#1A1816", fg=FG
                 ).pack(side="left", padx=12)
        for txt, cmd in [("⚙  Settings", self._open_settings),
                          ("☀  Theme",    self._toggle_theme),
                          ("🖼  Export Board", self._kb_export_image)]:
            tk.Button(topbar, text=txt, command=cmd, bg="#1A1816", fg=MUTED,
                      font=FONT_SMALL, relief="flat", padx=10, pady=4,
                      cursor="hand2", bd=0, activebackground=BG2,
                      activeforeground=FG).pack(side="right", padx=2)

        # ── Body ────────────────────────────────────────────────────
        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True)

        # Sidebar
        self._sidebar = tk.Frame(body, bg="#1A1816", width=164)
        self._sidebar.pack(side="left", fill="y")
        self._sidebar.pack_propagate(False)

        # Thin separator
        tk.Frame(body, bg=BG3, width=1).pack(side="left", fill="y")

        # Content area
        self._content = tk.Frame(body, bg=BG)
        self._content.pack(side="left", fill="both", expand=True)

        self._build_sidebar()
        self._build_tabs()

        # Env vars
        for k,e in [("stockfish_path","STOCKFISH_PATH"),
                     ("lc0_path","LC0_PATH"),("lc0_weights","LC0_WEIGHTS")]:
            if CFG.get(k): os.environ[e] = CFG[k]

        # Keyboard shortcuts — skip when focus is inside a text/entry widget
        def _not_typing(fn):
            """Return a wrapper that ignores the event if user is typing."""
            def _wrap(e):
                w = e.widget
                if isinstance(w, (tk.Entry, tk.Text, scrolledtext.ScrolledText)):
                    return   # let the widget handle it normally
                fn()
            return _wrap

        self.bind_all("<Left>",  _not_typing(lambda: self._kb_nav("back")))
        self.bind_all("<Right>", _not_typing(lambda: self._kb_nav("forward")))
        self.bind_all("<Home>",  _not_typing(lambda: self._kb_nav("start")))
        self.bind_all("<End>",   _not_typing(lambda: self._kb_nav("end")))
        self.bind_all("<space>", _not_typing(self._kb_hint))
        self.bind_all("<f>",     _not_typing(self._kb_flip))
        self.bind_all("<F>",     _not_typing(self._kb_flip))
        self.bind_all("<n>",     _not_typing(self._kb_new))
        self.bind_all("<N>",     _not_typing(self._kb_new))
        self.bind_all("<b>",     _not_typing(self._kb_blindfold))

        self._show_tab("PlayTab")
        self.after(300, self._check_engines)

    def _build_sidebar(self):
        for group_name, items in self.NAV_GROUPS:
            tk.Label(self._sidebar, text=group_name, bg="#1A1816",
                     fg="#555555", font=("Segoe UI",8),
                     anchor="w").pack(fill="x", padx=14, pady=(12,2))
            for icon, label, cls_name in items:
                b = tk.Button(
                    self._sidebar,
                    text=f"  {icon}  {label}",
                    anchor="w", bg="#1A1816", fg=FG2,
                    font=FONT_SMALL, relief="flat", bd=0,
                    padx=8, pady=7, cursor="hand2",
                    activebackground=BG2, activeforeground=FG,
                    command=lambda c=cls_name: self._show_tab(c))
                b.pack(fill="x", padx=4)
                self._nav_btns[cls_name] = b

    # Map of tab name -> class name string (resolved lazily at first use)
    TAB_CLASS_NAMES = {
        "PlayTab":"PlayTab","CoachTab":"CoachTab",
        "TournamentTab":"TournamentTab","OpeningPracticeTab":"OpeningPracticeTab",
        "SelfPlayTab":"SelfPlayTab","PuzzleTab":"PuzzleTab",
        "EndgameTab":"EndgameTab","SpacedRepTab":"SpacedRepTab",
        "MyPuzzlesTab":"MyPuzzlesTab","DrillTab":"DrillTab",
        "AnalyseTab":"AnalyseTab","AnnotationTab":"AnnotationTab",
        "HeatmapTab":"HeatmapTab","PredictTab":"PredictTab",
        "DatabaseTab":"DatabaseTab","RepertoireTab":"RepertoireTab",
        "LichessTab":"LichessTab","ProfileTab":"ProfileTab",
        "StatsTab":"StatsTab","PostGameReviewTab":"PostGameReviewTab",
        "LessonTab":"LessonTab","PatternTab":"PatternTab",
        "OpeningPrepTab":"OpeningPrepTab",
        "OpeningExplorerTab":"OpeningExplorerTab",
        "TablebaseTab":"TablebaseTab","ChesscomTab":"ChesscomTab",
        "SpeechTab":"SpeechTab","PositionEditorTab":"PositionEditorTab",
        "PuzzleDbTab":"PuzzleDbTab",
    }

    def _build_tabs(self):
        # Nothing to do at build time — tabs are instantiated lazily in _show_tab.
        pass

    def _get_tab(self, cls_name: str):
        """Return the frame for cls_name, creating it on first access."""
        if cls_name in self._tab_frames:
            return self._tab_frames[cls_name]
        import sys
        Cls = getattr(sys.modules[__name__], cls_name, None)
        if Cls is None:
            print(f"[warn] Tab class not found: {cls_name}")
            return None
        try:
            frame = Cls(self._content)
            frame.place(x=0, y=0, relwidth=1, relheight=1)
            frame.place_forget()
            self._tab_frames[cls_name] = frame
            return frame
        except Exception as ex:
            print(f"[warn] Could not create {cls_name}: {ex}")
            return None

    def _show_tab(self, cls_name: str):
        if self._active_tab:
            self._active_tab.place_forget()
            for k,v in self._tab_frames.items():
                if v is self._active_tab and k in self._nav_btns:
                    self._nav_btns[k].config(bg="#1A1816", fg=FG2)
        frame = self._get_tab(cls_name)
        if frame:
            self._active_tab = frame
            self._active_tab.place(x=0, y=0, relwidth=1, relheight=1)
            self._active_tab.lift()
            if cls_name in self._nav_btns:
                self._nav_btns[cls_name].config(bg=BG2, fg=FG)

    def _current_tab(self): return self._active_tab

    def _toggle_theme(self):
        IS_DARK_MODE[0] = not IS_DARK_MODE[0]
        apply_palette(DARK_PALETTE if IS_DARK_MODE[0] else LIGHT_PALETTE)
        bg_side  = "#1A1816" if IS_DARK_MODE[0] else "#E8E5DE"
        fg_muted = "#555555" if IS_DARK_MODE[0] else "#888888"
        self._sidebar.config(bg=bg_side)
        self.configure(bg=BG)
        self._content.config(bg=BG)
        # Update every widget in the sidebar
        for w in self._sidebar.winfo_children():
            try:
                wtype = w.winfo_class()
                if wtype == "Label":
                    w.config(bg=bg_side, fg=fg_muted)
                elif wtype == "Button":
                    w.config(bg=bg_side, activebackground=BG2)
                elif wtype == "Frame":
                    w.config(bg=bg_side)
                    for child in w.winfo_children():
                        try: child.config(bg=bg_side)
                        except Exception: pass
            except Exception:
                pass
        # Update nav buttons
        for cls_name, btn in self._nav_btns.items():
            is_active = (self._active_tab is not None and
                         type(self._active_tab).__name__ == cls_name)
            try:
                btn.config(bg=BG2 if is_active else bg_side,
                           fg=FG if is_active else FG2,
                           activebackground=BG2)
            except Exception:
                pass
        # Redraw all boards
        for frame in self._tab_frames.values():
            if hasattr(frame, "board_widget"):
                frame.board_widget.draw()

    def _on_close(self):
        try:
            p = self._tab_frames.get("PlayTab")
            if p and hasattr(p, "_autosave_game"):
                p._autosave_game()
        except Exception: pass
        self.destroy()

    def _open_settings(self): SettingsDialog(self)

    def _kb_nav(self, direction):
        tab = self._current_tab()
        if isinstance(tab, AnalyseTab):
            items = tab.tree.get_children()
            if not items: return
            sel = tab.tree.selection()
            if direction=="start": tab.tree.selection_set(items[0]); tab.tree.event_generate("<<TreeviewSelect>>")
            elif direction=="end": tab.tree.selection_set(items[-1]); tab.tree.event_generate("<<TreeviewSelect>>")
            elif sel:
                idx = items.index(sel[0])
                if direction=="back" and idx>0: tab.tree.selection_set(items[idx-1]); tab.tree.event_generate("<<TreeviewSelect>>")
                elif direction=="forward" and idx<len(items)-1: tab.tree.selection_set(items[idx+1]); tab.tree.event_generate("<<TreeviewSelect>>")
        for T,bk,fw,st,en in [(DatabaseTab,"_go_back","_go_forward","_go_start","_go_end"),
                               (AnnotationTab,"_go_back","_go_fwd","_go_start","_go_end"),
                               (LichessTab,"_go_back","_go_fwd","_go_start","_go_end")]:
            if isinstance(tab,T):
                m = {"back":bk,"forward":fw,"start":st,"end":en}.get(direction)
                if m and hasattr(tab,m): getattr(tab,m)()

    def _kb_hint(self):
        tab = self._current_tab()
        for T in (PlayTab,PuzzleTab,EndgameTab):
            if isinstance(tab,T) and hasattr(tab,"_hint"): tab._hint(); return

    def _kb_flip(self):
        tab = self._current_tab()
        if hasattr(tab,"board_widget"):
            tab.board_widget.flipped = not tab.board_widget.flipped
            tab.board_widget.draw()

    def _kb_new(self):
        tab = self._current_tab()
        if isinstance(tab,PlayTab):      tab._new_game()
        elif isinstance(tab,PuzzleTab):  tab._next()
        elif isinstance(tab,EndgameTab): tab._next()

    def _kb_blindfold(self):
        tab = self._current_tab()
        if hasattr(tab,"board_widget"):
            tab.board_widget.blindfold = not tab.board_widget.blindfold
            tab.board_widget.draw()

    def _kb_export_image(self):
        tab = self._current_tab()
        bw = getattr(tab,"board_widget",None)
        if not bw: return
        path = filedialog.asksaveasfilename(
            defaultextension=".png",
            filetypes=[("PNG","*.png"),("All","*.*")],
            initialfile="position.png")
        if path: bw.export_image(path)

    def _check_engines(self):
        from engine import StockfishEngine
        sf_path = CFG.get("stockfish_path","").strip()
        if not sf_path and not StockfishEngine.is_available():
            if messagebox.askyesno(
                "Engine Not Found",
                "Stockfish chess engine was not found.\n\n"
                "Most features require Stockfish to work.\n"
                "Download it free from stockfishchess.org\n\n"
                "Open Settings to set the path now?",
                icon="warning"):
                SettingsDialog(self)
        elif sf_path and not StockfishEngine.is_available():
            # Path set but binary not found at that location
            if messagebox.askyesno(
                "Engine Not Found",
                f"Stockfish was not found at:\n{sf_path}\n\n"
                "The path in Settings may be incorrect.\n"
                "Open Settings to fix it?",
                icon="warning"):
                SettingsDialog(self)



# ══════════════════════════════════════════════════════════════════════
# PUZZLE TAB
# ══════════════════════════════════════════════════════════════════════

class PuzzleTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        from features import PuzzleEngine, PUZZLE_TYPES
        self._engine    = PuzzleEngine()
        self._puzzle    = None
        self._board     = chess.Board()
        self._solved    = False
        self._attempts  = 0        # wrong attempts on current puzzle
        self._move_step = 0        # which move in the solution we're on
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="♞  Puzzle Mode", font=FONT_LG, bg=BG2, fg=FG).pack(side="left", padx=8)

        for txt, cmd, is_primary in [
            ("Next Puzzle",      self._next,           True),
            ("▶ Play Solution",  self._play_solution,  False),
            ("↺ Retry",          self._retry,          False),
            ("Hint",             self._hint,           False),
        ]:
            tk.Button(toolbar, text=txt, command=cmd,
                      bg=ACCENT if is_primary else BG3,
                      fg=BG if is_primary else FG,
                      font=FONT_SMALL, relief="flat", padx=10,
                      cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        # Board
        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")
        self._info_var = tk.StringVar(value="Press 'Next Puzzle' to begin")
        tk.Label(board_col, textvariable=self._info_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD, height=1).pack(anchor="w", padx=4)
        self.board_widget = BoardWidget(board_col, on_move=self._player_moved)
        self.board_widget.pack()

        # Right panel
        right = tk.Frame(main, bg=BG2, width=260)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Filters
        flt = tk.LabelFrame(right, text="Filter", bg=BG2, fg=ACCENT,
                             font=FONT_SMALL, bd=1, relief="groove")
        flt.pack(fill="x", padx=8, pady=8)
        tk.Label(flt, text="Difficulty:", bg=BG2, fg=FG2, font=FONT_SMALL).grid(row=0, column=0, padx=6, pady=4, sticky="w")
        self._diff_var = tk.StringVar(value="Any")
        ttk.Combobox(flt, textvariable=self._diff_var,
                     values=["Any","1 ★","2 ★★","3 ★★★"],
                     width=8, state="readonly").grid(row=0, column=1, padx=6)
        tk.Label(flt, text="Type:", bg=BG2, fg=FG2, font=FONT_SMALL).grid(row=1, column=0, padx=6, sticky="w")
        self._type_var = tk.StringVar(value="Any")
        from features import PUZZLE_TYPES
        ttk.Combobox(flt, textvariable=self._type_var,
                     values=["Any"] + PUZZLE_TYPES,
                     width=14, state="readonly").grid(row=1, column=1, padx=6, pady=4)

        # Score
        score_frame = tk.Frame(right, bg=BG3)
        score_frame.pack(fill="x", padx=8, pady=(0,8))
        self._score_var = tk.StringVar(value="✓ 0   ✗ 0   Streak: 0")
        tk.Label(score_frame, textvariable=self._score_var,
                 bg=BG3, fg=FG, font=FONT_BOLD).pack(pady=8)

        # Result feedback
        self._result_var = tk.StringVar(value="")
        self._result_lbl = tk.Label(right, textvariable=self._result_var,
                                    bg=BG2, fg=FG, font=("Segoe UI", 11, "italic"),
                                    wraplength=240)
        self._result_lbl.pack(padx=8, pady=4)

        # Solution display (hidden until solved/failed)
        tk.Label(right, text="Hint / Solution:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(8,0))
        self._hint_text = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG2, font=FONT_SMALL,
            height=5, state="disabled", relief="flat", wrap="word")
        self._hint_text.pack(fill="x", padx=8, pady=4)

    def _next(self):
        diff_map = {"Any": None, "1 ★": 1, "2 ★★": 2, "3 ★★★": 3}
        diff = diff_map.get(self._diff_var.get())
        ptype = None if self._type_var.get() == "Any" else self._type_var.get()
        self._puzzle    = self._engine.next_puzzle(difficulty=diff, ptype=ptype)
        self._board     = chess.Board(self._puzzle["fen"])
        self._solved    = False
        self._attempts  = 0
        self._move_step = 0
        self.board_widget.set_board(self._board)
        side = "White" if self._board.turn == chess.WHITE else "Black"
        stars = "★" * self._puzzle["diff"]
        self._info_var.set(f"{self._puzzle['type']}  {stars}  —  {side} to move")
        self._result_var.set("")
        self._result_lbl.config(fg=FG)
        self._set_hint(f"💡 Hint after 2 wrong attempts.  Solution after 3.")
        self._update_score()

    def _hint(self):
        if self._puzzle:
            self._set_hint(f"💡  {self._engine.get_hint()}")

    def _player_moved(self, move: chess.Move):
        if not self._puzzle or self._solved:
            return

        correct, done, msg = self._engine.submit_move(self._board, move)

        if correct:
            # Good move — advance through the solution
            self._board.push(move)
            self._move_step += 1
            self.board_widget.set_board(self._board)
            sound_move()

            if done:
                # Puzzle complete — full success
                self._solved = True
                self._result_var.set("✓  Solved!")
                self._result_lbl.config(fg=GREEN)
                self._set_hint("Well done! Press Next Puzzle to continue.")
                self._engine.correct   += 1
                self._engine.streak    += 1
                self._engine.total     += 1
            else:
                # More moves to go — play opponent response automatically
                self._result_var.set(f"✓  Keep going… (move {self._move_step})")
                self._result_lbl.config(fg=GREEN)
                # Play opponent reply if the engine provides one
                opp_move = self._get_opponent_reply_move(self._board, self._move_step)
                if opp_move:
                    self._board.push(opp_move)
                    self.board_widget.set_board(self._board, opp_move)
                    self._move_step += 1

        else:
            # Wrong move
            self._attempts += 1
            sound_capture()
            # Always revert to last correct position
            self.board_widget.set_board(self._board)

            if self._attempts == 1:
                self._result_var.set("✗  Incorrect — try again  (attempt 1/3)")
                self._result_lbl.config(fg=YELLOW)
                self._set_hint("That is not the right move. Think again.")

            elif self._attempts == 2:
                self._result_var.set("✗  Incorrect — one more try  (attempt 2/3)")
                self._result_lbl.config(fg=YELLOW)
                hint = self._engine.get_hint()
                self._set_hint(f"💡 Hint: {hint}")

            else:
                # 3rd wrong attempt — show full explanation
                self._solved = True
                self._result_var.set("✗  Puzzle failed after 3 attempts")
                self._result_lbl.config(fg=RED)
                self._engine.total  += 1
                self._engine.streak  = 0
                # Build solution text
                sol_moves   = self._puzzle.get("moves", [])
                sol_board   = chess.Board(self._puzzle["fen"])
                sol_tokens  = []
                for i, uci in enumerate(sol_moves):
                    mv = chess.Move.from_uci(uci)
                    if mv in sol_board.legal_moves:
                        prefix = f"{sol_board.fullmove_number}." if sol_board.turn == chess.WHITE else "…"
                        sol_tokens.append(f"{prefix}{sol_board.san(mv)}")
                        sol_board.push(mv)
                sol_line = "  ".join(sol_tokens)
                notes    = self._puzzle.get("notes","")
                theme    = self._puzzle.get("type","")
                expl = []
                if theme:
                    theme_tips = {
                        "Fork":      "A fork attacks two pieces at once — find the square where your piece attacks both targets simultaneously.",
                        "Pin":       "A pin ties a piece to a more valuable piece behind it. Attack the pinned piece to win material.",
                        "Skewer":    "A skewer attacks a valuable piece; when it moves, you capture what was behind it.",
                        "Mate in 1": "Look for a checking move that the opponent cannot escape.",
                        "Mate in 2": "Find the forcing sequence — start with a check or strong threat.",
                        "Back Rank": "The back rank is weak when the king is trapped. Bring a rook or queen to the 8th rank.",
                        "Hanging":   "A hanging piece is undefended — capture it with your least valuable attacker.",
                    }
                    tip = theme_tips.get(theme, "")
                    if tip:
                        expl.append(tip)
                if notes:
                    expl.append(notes)
                expl_text = "  ".join(expl) if expl else "Study this pattern and look for it in your games."
                self._set_hint(
                    f"Solution:  {sol_line}\n\n"
                    f"{expl_text}"
                )
                # Show the solution position on the board
                self.board_widget.set_board(sol_board)

        self._update_score()

    def _retry(self):
        """Reset current puzzle to initial position — free retry, no penalty."""
        if not self._puzzle:
            return
        self._board     = chess.Board(self._puzzle["fen"])
        self._solved    = False
        self._attempts  = 0
        self._move_step = 0
        self.board_widget.set_board(self._board)
        side = "White" if self._board.turn == chess.WHITE else "Black"
        self._info_var.set(f"{self._puzzle['type']}  {'★'*self._puzzle['diff']}  —  {side} to move")
        self._result_var.set("")
        self._result_lbl.config(fg=FG)
        self._set_hint("Position reset. Give it another try!")

    def _play_solution(self):
        """Animate through the full solution move by move."""
        if not self._puzzle:
            return
        self._solved = True
        self._result_var.set("Solution playing…")
        self._result_lbl.config(fg=ACCENT)
        sol_board = chess.Board(self._puzzle["fen"])
        moves     = self._puzzle.get("moves", [])
        self._animate_solution(sol_board, moves, 0)

    def _animate_solution(self, board, moves, idx):
        """Recursive step-through of solution moves with 700ms delay."""
        if idx >= len(moves):
            self._result_var.set("✓  Solution complete")
            self._result_lbl.config(fg=GREEN)
            # Show explanation
            theme    = self._puzzle.get("type","")
            notes    = self._puzzle.get("notes","")
            theme_tips = {
                "Fork":      "A fork attacks two pieces simultaneously — find the square where one piece threatens both.",
                "Pin":       "A pin ties a piece to something more valuable behind it. Attack the pinned piece.",
                "Skewer":    "Attack a valuable piece; when it moves, capture what was behind it.",
                "Mate in 1": "One checking move your opponent cannot escape.",
                "Mate in 2": "Force mate in two with a check or decisive threat first.",
                "Back Rank": "The king is trapped on the back rank. Rook or queen to the 8th rank wins.",
                "Hanging":   "Capture the undefended piece with your least valuable attacker.",
            }
            tip = theme_tips.get(theme,"")
            self._set_hint((tip + ("  " if tip and notes else "") + (notes or "")) or
                           "Study this pattern and look for it in your games.")
            return
        try:
            mv = chess.Move.from_uci(moves[idx])
            if mv in board.legal_moves:
                board.push(mv)
                self.board_widget.set_board(board.copy(), mv)
                sound_move()
        except Exception:
            pass
        self.after(700, lambda b=board, m=moves, i=idx+1: self._animate_solution(b, m, i))

    def _get_opponent_reply_move(self, board, step):
        """Return the opponent's reply at this step from the puzzle solution, or None."""
        try:
            moves = self._puzzle.get("moves", [])
            if step < len(moves):
                mv = chess.Move.from_uci(moves[step])
                if mv in board.legal_moves:
                    return mv
        except Exception:
            pass
        return None

    def _update_score(self):
        e = self._engine
        self._score_var.set(f"✓ {e.correct}   ✗ {e.total - e.correct}   Streak: {e.streak}   Accuracy: {e.accuracy:.0f}%")

    def _set_hint(self, text: str):
        self._hint_text.config(state="normal")
        self._hint_text.delete("1.0", "end")
        if text:
            self._hint_text.insert("end", text)
        self._hint_text.config(state="disabled")


# ══════════════════════════════════════════════════════════════════════
# STATS TAB
# ══════════════════════════════════════════════════════════════════════

class StatsTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        from features import StatsDB
        self._db = StatsDB.load()
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="📊  Your Progress", font=FONT_LG, bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Refresh", command=self._refresh,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)

        # Stats cards row
        self._cards_frame = tk.Frame(self, bg=BG)
        self._cards_frame.pack(fill="x", padx=12, pady=8)

        # Accuracy chart canvas
        chart_frame = tk.LabelFrame(self, text="Accuracy over last 20 games",
                                    bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                    bd=1, relief="groove")
        chart_frame.pack(fill="both", expand=True, padx=12, pady=(0,8))
        self._chart = tk.Canvas(chart_frame, bg=BG2, highlightthickness=0, height=220)
        self._chart.pack(fill="both", expand=True, padx=8, pady=8)
        self._chart.bind("<Configure>", lambda e: self._draw_chart())

        self._refresh()

    def _stat_card(self, parent, label, value, colour=None):
        f = tk.Frame(parent, bg=BG3, padx=14, pady=10)
        f.pack(side="left", padx=6, pady=4, fill="x", expand=True)
        tk.Label(f, text=value, bg=BG3,
                 fg=colour or ACCENT, font=("Segoe UI", 22)).pack()
        tk.Label(f, text=label, bg=BG3, fg=FG2, font=FONT_SMALL).pack()

    def _refresh(self):
        from features import StatsDB
        self._db = StatsDB.load()
        s = self._db.summary()
        for w in self._cards_frame.winfo_children():
            w.destroy()

        if not s:
            tk.Label(self._cards_frame,
                     text="No games recorded yet. Play some games in the Coach or Play tab.",
                     bg=BG, fg=MUTED, font=FONT_SMALL).pack(pady=20)
            return

        trend = s.get("trend", 0)
        trend_str = f"↑ {trend:+.1f}%" if trend >= 0 else f"↓ {trend:.1f}%"
        trend_col  = GREEN if trend >= 0 else RED

        self._stat_card(self._cards_frame, "Games Played",   str(s["games"]))
        self._stat_card(self._cards_frame, "Avg Accuracy",   f"{s['avg_accuracy']}%", ACCENT)
        self._stat_card(self._cards_frame, "Avg CPL",        str(s["avg_cpl"]), YELLOW)
        self._stat_card(self._cards_frame, "Avg Blunders",   str(s["avg_blunders"]), RED)
        self._stat_card(self._cards_frame, "Win Rate",       f"{s['win_rate']}%", GREEN)
        self._stat_card(self._cards_frame, "Trend (5 games)",trend_str, trend_col)
        self._draw_chart()

    def _draw_chart(self):
        s = self._db.summary()
        self._chart.delete("all")
        w = self._chart.winfo_width()  or 600
        h = self._chart.winfo_height() or 220
        if not s or not s.get("recent_accuracies"):
            self._chart.create_text(w//2, h//2, text="No data yet",
                                    fill=MUTED, font=FONT_SMALL)
            return

        accs  = s["recent_accuracies"]
        dates = s.get("recent_dates", [])
        n = len(accs)
        if n < 2:
            return

        pad_l, pad_r, pad_t, pad_b = 48, 16, 16, 36
        chart_w = w - pad_l - pad_r
        chart_h = h - pad_t - pad_b
        mn, mx  = 0, 100

        def cx(i): return pad_l + i * chart_w / (n - 1)
        def cy(v): return pad_t + chart_h - (v - mn) / (mx - mn) * chart_h

        # Grid lines at 25, 50, 75, 100
        for pct in (25, 50, 75, 100):
            y = cy(pct)
            self._chart.create_line(pad_l, y, w - pad_r, y,
                                    fill=BG3, width=1, dash=(4,4))
            self._chart.create_text(pad_l - 6, y, text=str(pct),
                                    fill=MUTED, font=("Segoe UI", 7), anchor="e")

        # Area fill (gradient approximated with 20 bands)
        for i in range(n - 1):
            x1, y1 = cx(i),   cy(accs[i])
            x2, y2 = cx(i+1), cy(accs[i+1])
            for band in range(20):
                alpha = 0.35 - band * 0.017
                # approximate alpha with colour blending
                r = int(0x81 * alpha + 0x30 * (1-alpha))
                g2 = int(0xB6 * alpha + 0x2E * (1-alpha))
                b2 = int(0x4C * alpha + 0x2B * (1-alpha))
                col = f"#{r:02x}{g2:02x}{b2:02x}"
                yoff = band * (h / 20)
                self._chart.create_polygon(
                    x1, y1 + yoff, x2, y2 + yoff,
                    x2, y2 + yoff + h/20, x1, y1 + yoff + h/20,
                    fill=col, outline="")

        # Line
        pts = []
        for i in range(n):
            pts += [cx(i), cy(accs[i])]
        self._chart.create_line(pts, fill=ACCENT, width=2, smooth=True)

        # Dots + tooltips
        for i in range(n):
            x, y = cx(i), cy(accs[i])
            self._chart.create_oval(x-4, y-4, x+4, y+4,
                                    fill=ACCENT, outline=BG2, width=2)

        # X axis labels (every 5th)
        for i, d in enumerate(dates):
            if i % max(1, n//5) == 0:
                self._chart.create_text(cx(i), h - 6,
                                        text=d[5:] if len(d) >= 7 else d,
                                        fill=MUTED, font=("Segoe UI", 7))


# ══════════════════════════════════════════════════════════════════════
# HEATMAP TAB
# ══════════════════════════════════════════════════════════════════════

class HeatmapTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._board = chess.Board()
        self._mode  = tk.StringVar(value="control")
        self._side  = tk.StringVar(value="both")
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="🌡  Board Heatmap", font=FONT_LG, bg=BG2, fg=FG).pack(side="left", padx=8)

        # Mode selector
        for txt, val in [("Square Control","control"),("Piece Mobility","mobility"),("King Safety","king_safety")]:
            tk.Radiobutton(toolbar, text=txt, variable=self._mode, value=val,
                           bg=BG2, fg=FG, selectcolor=BG3, font=FONT_SMALL,
                           command=self._redraw).pack(side="left", padx=6)

        # Side selector
        for txt, val in [("White","white"),("Black","black"),("Both","both")]:
            tk.Radiobutton(toolbar, text=txt, variable=self._side, value=val,
                           bg=BG2, fg=MUTED, selectcolor=BG3, font=FONT_SMALL,
                           activeforeground=FG, command=self._redraw).pack(side="right", padx=4)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        # Heat canvas
        self._canvas = tk.Canvas(main, width=576, height=576, bg=BG,
                                 highlightthickness=2, highlightbackground=BG3)
        self._canvas.pack(side="left")

        # FEN input + legend
        right = tk.Frame(main, bg=BG2, width=280)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        tk.Label(right, text="Position (FEN or paste PGN move):",
                 bg=BG2, fg=FG2, font=FONT_SMALL).pack(anchor="w", padx=8, pady=(12,2))
        self._fen_var = tk.StringVar(value=chess.STARTING_FEN)
        fen_entry = tk.Entry(right, textvariable=self._fen_var,
                             bg=BG3, fg=FG, font=("Consolas", 9),
                             relief="flat", insertbackground=FG)
        fen_entry.pack(fill="x", padx=8, pady=2)
        tk.Button(right, text="Apply FEN", command=self._apply_fen,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(anchor="w", padx=8, pady=4)
        tk.Button(right, text="Reset to Start", command=self._reset,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(anchor="w", padx=8, pady=(0,8))

        # Legend
        legend = tk.LabelFrame(right, text="Legend", bg=BG2, fg=ACCENT,
                               font=FONT_SMALL, bd=1, relief="groove")
        legend.pack(fill="x", padx=8, pady=8)
        items = [
            ("#2D7A2D", "Green — White controls / safe"),
            ("#7A2D2D", "Red — Black controls / unsafe"),
            ("#7A6A2D", "Yellow — Contested / neutral"),
            ("#EEEED2", "Light — No activity"),
        ]
        for col, txt in items:
            row = tk.Frame(legend, bg=BG2)
            row.pack(anchor="w", padx=8, pady=2)
            tk.Label(row, bg=col, width=3, height=1).pack(side="left", padx=4)
            tk.Label(row, text=txt, bg=BG2, fg=FG2, font=FONT_SMALL).pack(side="left")

        # Explanation
        self._explain = tk.Label(right,
            text="Square Control: shows how many attackers each side has on each square.",
            bg=BG2, fg=MUTED, font=("Segoe UI", 9, "italic"),
            wraplength=250, justify="left")
        self._explain.pack(padx=8, pady=8, anchor="w")

        self._redraw()

    def _apply_fen(self):
        try:
            self._board = chess.Board(self._fen_var.get().strip())
            self._redraw()
        except Exception:
            self._fen_var.set("Invalid FEN")

    def _reset(self):
        self._board = chess.Board()
        self._fen_var.set(chess.STARTING_FEN)
        self._redraw()

    def _compute_control(self):
        """Returns 64-item list of (white_attacks, black_attacks) per square."""
        result = []
        for sq in chess.SQUARES:
            wa = len(self._board.attackers(chess.WHITE, sq))
            ba = len(self._board.attackers(chess.BLACK, sq))
            result.append((wa, ba))
        return result

    def _compute_mobility(self):
        """Returns 64-item list of mobility score per square (pseudo-count)."""
        result = [0.0] * 64
        for sq in chess.SQUARES:
            piece = self._board.piece_at(sq)
            if piece is None:
                continue
            # Count squares this piece attacks
            attacks = len(list(self._board.attacks(sq)))
            sign = 1 if piece.color == chess.WHITE else -1
            result[sq] = sign * attacks
        return result

    def _compute_king_safety(self):
        """Returns 64-item list: positive = safer for white, negative = safer for black."""
        result = [0.0] * 64
        for colour in (chess.WHITE, chess.BLACK):
            king_sq = self._board.king(colour)
            if king_sq is None:
                continue
            sign = 1 if colour == chess.WHITE else -1
            for sq in chess.SQUARES:
                dist = chess.square_distance(king_sq, sq)
                if dist <= 2:
                    result[sq] += sign * (3 - dist)
        return result

    def _sq_colour(self, mode, data, sq) -> str:
        if mode == "control":
            wa, ba = data[sq]
            side = self._side.get()
            if side == "white":
                ba = 0
            elif side == "black":
                wa = 0
            diff = wa - ba
            if diff > 0:
                intensity = min(diff * 40, 200)
                return f"#{0:02x}{intensity:02x}{0:02x}"
            elif diff < 0:
                intensity = min(abs(diff) * 40, 200)
                return f"#{intensity:02x}{0:02x}{0:02x}"
            else:
                return "#3A3A2A" if (wa + ba > 0) else ""

        elif mode == "mobility":
            v = data[sq]
            if v > 0:
                i = min(int(v * 20), 200)
                return f"#{0:02x}{i:02x}{0:02x}"
            elif v < 0:
                i = min(int(abs(v) * 20), 200)
                return f"#{i:02x}{0:02x}{0:02x}"
            return ""

        else:  # king_safety
            v = data[sq]
            if v > 0:
                i = min(int(v * 30), 200)
                return f"#{0:02x}{i:02x}{0:02x}"
            elif v < 0:
                i = min(int(abs(v) * 30), 200)
                return f"#{i:02x}{0:02x}{0:02x}"
            return ""

    def _redraw(self):
        mode = self._mode.get()
        if mode == "control":
            data = self._compute_control()
            self._explain.config(text="Square Control: green = White has more attackers, red = Black has more. Contested squares are dark yellow.")
        elif mode == "mobility":
            data = self._compute_mobility()
            self._explain.config(text="Piece Mobility: intensity shows how many squares each piece controls. Green = White's active pieces, red = Black's.")
        else:
            data = self._compute_king_safety()
            self._explain.config(text="King Safety: shows how close each square is to each king. Green = near White king, red = near Black king.")

        self._canvas.delete("all")
        SQ = 72
        files = "abcdefgh"
        lf = ("Segoe UI", 7)

        for rank in range(8):
            for file in range(8):
                sq  = chess.square(file, rank)
                x   = file * SQ
                y   = (7 - rank) * SQ
                is_light = (rank + file) % 2 == 1

                # Base square
                base = LIGHT_SQ if is_light else DARK_SQ
                self._canvas.create_rectangle(x, y, x+SQ, y+SQ, fill=base, outline="")

                # Heat overlay
                heat_col = self._sq_colour(mode, data, sq)
                if heat_col:
                    self._canvas.create_rectangle(x+2, y+2, x+SQ-2, y+SQ-2,
                                                  fill=heat_col, outline="", stipple="gray50")

                # Piece
                piece = self._board.piece_at(sq)
                if piece:
                    sym = PIECE_UNICODE.get((piece.piece_type, piece.color), "")
                    fg  = "#FFFFFF" if piece.color == chess.WHITE else "#1A120B"
                    font = ("Segoe UI Symbol", int(SQ * 0.55))
                    self._canvas.create_text(x+SQ//2+1, y+SQ//2+2, text=sym,
                                             font=font, fill="#333333")
                    self._canvas.create_text(x+SQ//2, y+SQ//2, text=sym,
                                             font=font, fill=fg)

                # Coordinate labels
                if rank == 0:
                    self._canvas.create_text(x+SQ-5, y+SQ-5, text=files[file],
                                             font=lf, anchor="se",
                                             fill=DARK_SQ if is_light else LIGHT_SQ)
                if file == 0:
                    self._canvas.create_text(x+5, y+5, text=str(rank+1),
                                             font=lf, anchor="nw",
                                             fill=LIGHT_SQ if is_light else DARK_SQ)


# ══════════════════════════════════════════════════════════════════════
# GAME DATABASE TAB
# ══════════════════════════════════════════════════════════════════════

class DatabaseTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        from features import FAMOUS_GAMES, search_games
        self._games       = FAMOUS_GAMES
        self._current     = None
        self._pgn_game    = None
        self._node        = None
        self._autoplay_on = False
        self._autoplay_id = None
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="📖  Famous Games", font=FONT_LG, bg=BG2, fg=FG).pack(side="left", padx=8)

        # Search bar
        search_frame = tk.Frame(self, bg=BG2)
        search_frame.pack(fill="x", padx=8, pady=4)
        tk.Label(search_frame, text="Search:", bg=BG2, fg=FG2, font=FONT_SMALL).pack(side="left")
        self._search_var = tk.StringVar()
        tk.Entry(search_frame, textvariable=self._search_var, bg=BG3, fg=FG,
                 font=FONT_SMALL, relief="flat", insertbackground=FG,
                 width=24).pack(side="left", padx=6)
        tk.Button(search_frame, text="Search", command=self._search,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="left")
        tk.Button(search_frame, text="Show All", command=self._show_all,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="left", padx=4)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        # Left: game list
        list_frame = tk.Frame(main, bg=BG2, width=320)
        list_frame.pack(side="left", fill="y")
        list_frame.pack_propagate(False)

        self._game_list = tk.Listbox(list_frame, bg=BG2, fg=FG, font=FONT_SMALL,
                                     selectbackground="#4A7C3F", selectforeground="white",
                                     relief="flat", activestyle="none",
                                     selectmode="browse")
        self._game_list.pack(fill="both", expand=True, padx=4, pady=4)
        self._game_list.bind("<<ListboxSelect>>", self._on_select)

        # Right: board + game info
        right = tk.Frame(main, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(8,0))

        board_col = tk.Frame(right, bg=BG)
        board_col.pack(side="left")
        self.board_widget = BoardWidget(board_col)
        self.board_widget.pack()

        # Nav buttons
        nav = tk.Frame(board_col, bg=BG)
        nav.pack(fill="x", pady=4)
        for sym, cmd in [("⟨⟨", self._go_start), ("⟨", self._go_back),
                          ("⟩", self._go_forward), ("⟩⟩", self._go_end)]:
            tk.Button(nav, text=sym, command=cmd,
                      bg=BG3, fg=FG, font=FONT_BOLD, relief="flat",
                      padx=12, cursor="hand2").pack(side="left", padx=2)
        self._autoplay_btn = tk.Button(nav, text="▶ Auto-Play",
                                        command=self._toggle_autoplay,
                                        bg=ACCENT, fg=BG, font=FONT_SMALL,
                                        relief="flat", padx=10, cursor="hand2")
        self._autoplay_btn.pack(side="left", padx=8)
        # Speed slider
        tk.Label(nav, text="Speed:", bg=BG, fg=MUTED,
                 font=FONT_SMALL).pack(side="left", padx=(8,2))
        self._speed_var = tk.IntVar(value=800)
        tk.Scale(nav, from_=200, to=2000, orient="horizontal",
                 variable=self._speed_var, resolution=100,
                 bg=BG, fg=FG, highlightthickness=0,
                 troughcolor=BG3, length=100, showvalue=False).pack(side="left")
        self._autoplay_on  = False
        self._autoplay_id  = None

        # Game info panel
        info_frame = tk.Frame(right, bg=BG2, width=280)
        info_frame.pack(side="left", fill="both", expand=True, padx=(8,0))
        info_frame.pack_propagate(False)

        self._title_var = tk.StringVar(value="Select a game")
        tk.Label(info_frame, textvariable=self._title_var,
                 bg=BG2, fg=ACCENT, font=FONT_BOLD,
                 wraplength=260, justify="left").pack(padx=8, pady=(12,4), anchor="w")

        self._meta_var = tk.StringVar(value="")
        tk.Label(info_frame, textvariable=self._meta_var,
                 bg=BG2, fg=FG2, font=FONT_SMALL,
                 wraplength=260, justify="left").pack(padx=8, pady=(0,8), anchor="w")

        tk.Label(info_frame, text="Notes:", bg=BG2, fg=MUTED, font=FONT_SMALL).pack(anchor="w", padx=8)
        self._notes_text = scrolledtext.ScrolledText(
            info_frame, bg=BG3, fg=FG, font=("Segoe UI", 10, "italic"),
            height=6, wrap="word", relief="flat", state="disabled")
        self._notes_text.pack(fill="x", padx=8, pady=4)

        tk.Label(info_frame, text="Move list:", bg=BG2, fg=MUTED, font=FONT_SMALL).pack(anchor="w", padx=8)
        self._move_text = scrolledtext.ScrolledText(
            info_frame, bg=BG3, fg=FG, font=FONT_MONO,
            height=8, wrap="word", relief="flat", state="disabled")
        self._move_text.pack(fill="both", expand=True, padx=8, pady=4)

        self._show_all()

    def _show_all(self):
        self._search_var.set("")
        self._populate(self._games)

    def _search(self):
        from features import search_games
        results = search_games(query=self._search_var.get())
        self._populate(results)

    def _populate(self, games):
        self._game_list.delete(0, "end")
        self._filtered = games
        for g in games:
            self._game_list.insert("end", f"{g['year']}  {g['white']} vs {g['black']}")

    def _on_select(self, _):
        sel = self._game_list.curselection()
        if not sel:
            return
        self._current = self._filtered[sel[0]]
        from features import load_game_pgn
        self._pgn_game = load_game_pgn(self._current)
        self._node     = self._pgn_game
        self._update_display()

    def _update_display(self):
        if not self._current or not self._pgn_game:
            return
        g = self._current
        self._title_var.set(f"{g['white']}  vs  {g['black']}")
        self._meta_var.set(f"{g['event']}  ·  {g['year']}  ·  {g['opening']}  ·  {g['result']}")

        self._notes_text.config(state="normal")
        self._notes_text.delete("1.0","end")
        self._notes_text.insert("end", g.get("notes",""))
        self._notes_text.config(state="disabled")

        # Rebuild board from mainline up to current node
        b = self._pgn_game.board()
        lm = None
        for move in self._pgn_game.mainline_moves():
            if self._node == self._pgn_game:
                break
            # walk to node
            b.push(move)
            lm = move
        # Actually replay to self._node
        b2 = self._pgn_game.board()
        lm2 = None
        node = self._pgn_game
        while node != self._node and node.variations:
            node = node.variations[0]
            lm2 = node.move
            b2.push(node.move)
        self.board_widget.set_board(b2, lm2)

        # Move list
        tmp = self._pgn_game.board()
        tokens = []
        for i, mv in enumerate(self._pgn_game.mainline_moves()):
            if i % 2 == 0:
                tokens.append(f"{i//2+1}.")
            tokens.append(tmp.san(mv))
            tmp.push(mv)
        self._move_text.config(state="normal")
        self._move_text.delete("1.0","end")
        self._move_text.insert("end", " ".join(tokens))
        self._move_text.config(state="disabled")

    def _toggle_autoplay(self):
        if self._autoplay_on:
            self._stop_autoplay()
        else:
            self._start_autoplay()

    def _start_autoplay(self):
        if not self._pgn_game:
            return
        self._autoplay_on = True
        self._autoplay_btn.config(text="⏹ Stop", bg=RED)
        self._step_autoplay()

    def _stop_autoplay(self):
        self._autoplay_on = False
        self._autoplay_btn.config(text="▶ Auto-Play", bg=ACCENT)
        if self._autoplay_id:
            try: self.after_cancel(self._autoplay_id)
            except Exception: pass
            self._autoplay_id = None

    def _step_autoplay(self):
        if not self._autoplay_on:
            return
        if self._node and self._node.variations:
            self._node = self._node.variations[0]
            self._update_display()
            sound_move()
            self._autoplay_id = self.after(self._speed_var.get(), self._step_autoplay)
        else:
            # Reached end of game
            self._stop_autoplay()

    def _go_start(self):
        if self._pgn_game:
            self._stop_autoplay()
            self._node = self._pgn_game
            self._update_display()

    def _go_end(self):
        if self._pgn_game:
            self._stop_autoplay()
            node = self._pgn_game
            while node.variations:
                node = node.variations[0]
            self._node = node
            self._update_display()

    def _go_forward(self):
        if self._node and self._node.variations:
            self._stop_autoplay()
            self._node = self._node.variations[0]
            self._update_display()

    def _go_back(self):
        if self._node and self._node.parent:
            self._stop_autoplay()
            self._node = self._node.parent
            self._update_display()


# ══════════════════════════════════════════════════════════════════════
# REPERTOIRE BUILDER TAB
# ══════════════════════════════════════════════════════════════════════

class RepertoireTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        from features import RepertoireDB
        self._db    = RepertoireDB()
        self._board = chess.Board()
        self._moves: list = []     # UCI strings being recorded
        self._recording = False
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="📋  Repertoire Builder", font=FONT_LG, bg=BG2, fg=FG).pack(side="left", padx=8)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        # Board column
        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")

        btn_row = tk.Frame(board_col, bg=BG)
        btn_row.pack(fill="x", pady=(0,4))
        self._rec_btn = tk.Button(btn_row, text="⏺  Record Line",
                                  command=self._toggle_record,
                                  bg=ACCENT, fg=BG, font=FONT_SMALL,
                                  relief="flat", padx=10, cursor="hand2")
        self._rec_btn.pack(side="left", padx=(0,4))
        tk.Button(btn_row, text="↩  Undo", command=self._undo,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="left", padx=4)
        tk.Button(btn_row, text="⟳  Reset", command=self._reset,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="left", padx=4)

        self.board_widget = BoardWidget(board_col, on_move=self._record_move)
        self.board_widget.pack()

        # Move display under board
        self._move_var = tk.StringVar(value="Play moves on the board to record a line")
        tk.Label(board_col, textvariable=self._move_var,
                 bg=BG, fg=MUTED, font=("Segoe UI", 9, "italic"),
                 wraplength=576).pack(pady=4)

        # Right panel: save form + line list
        right = tk.Frame(main, bg=BG2, width=300)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Save form
        save = tk.LabelFrame(right, text="Save current line",
                             bg=BG2, fg=ACCENT, font=FONT_SMALL,
                             bd=1, relief="groove")
        save.pack(fill="x", padx=8, pady=8)

        tk.Label(save, text="Name:", bg=BG2, fg=FG, font=FONT_SMALL).grid(
            row=0, column=0, padx=6, pady=4, sticky="e")
        self._name_var = tk.StringVar()
        tk.Entry(save, textvariable=self._name_var, bg=BG3, fg=FG,
                 font=FONT_SMALL, relief="flat", insertbackground=FG,
                 width=18).grid(row=0, column=1, padx=4, pady=4, sticky="ew")

        tk.Label(save, text="Colour:", bg=BG2, fg=FG, font=FONT_SMALL).grid(
            row=1, column=0, padx=6, sticky="e")
        self._colour_var = tk.StringVar(value="white")
        ttk.Combobox(save, textvariable=self._colour_var,
                     values=["white","black"], width=8,
                     state="readonly").grid(row=1, column=1, padx=4, pady=4, sticky="w")

        tk.Label(save, text="Notes:", bg=BG2, fg=FG, font=FONT_SMALL).grid(
            row=2, column=0, padx=6, sticky="ne")
        self._notes_entry = tk.Text(save, bg=BG3, fg=FG, font=FONT_SMALL,
                                    height=3, width=18, relief="flat",
                                    insertbackground=FG)
        self._notes_entry.grid(row=2, column=1, padx=4, pady=4, sticky="ew")

        tk.Button(save, text="💾  Save Line", command=self._save_line,
                  bg=GREEN, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").grid(row=3, column=0, columnspan=2, pady=6)

        # Saved lines list
        tk.Label(right, text="Saved lines:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(4,0))

        self._line_list = tk.Listbox(right, bg=BG3, fg=FG, font=FONT_SMALL,
                                     selectbackground="#4A7C3F",
                                     selectforeground="white",
                                     relief="flat", activestyle="none",
                                     height=8)
        self._line_list.pack(fill="x", padx=8, pady=4)
        self._line_list.bind("<<ListboxSelect>>", self._load_line)

        btn_row2 = tk.Frame(right, bg=BG2)
        btn_row2.pack(fill="x", padx=8)
        tk.Button(btn_row2, text="Delete", command=self._delete_line,
                  bg=RED, fg="white", font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="left")
        tk.Button(btn_row2, text="Export PGN", command=self._export,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="left", padx=6)

        self._refresh_list()

    def _toggle_record(self):
        self._recording = not self._recording
        if self._recording:
            self._rec_btn.config(text="⏹  Stop Recording", bg=RED, fg="white")
            self._reset()
        else:
            self._rec_btn.config(text="⏺  Record Line", bg=ACCENT, fg=BG)

    def _record_move(self, move: chess.Move):
        if not self._recording:
            return
        self._moves.append(move.uci())
        self._board.push(move)   # keep self._board in sync
        self._update_move_display()

    def _undo(self):
        if self._moves:
            self._moves.pop()
            self._board = chess.Board()
            for uci in self._moves:
                self._board.push(chess.Move.from_uci(uci))
            self.board_widget.set_board(self._board)
            self._update_move_display()

    def _reset(self):
        self._moves = []
        self._board = chess.Board()
        self.board_widget.set_board(self._board)
        self._move_var.set("Play moves on the board to record a line")

    def _update_move_display(self):
        b = chess.Board()
        tokens = []
        for i, uci in enumerate(self._moves):
            mv = chess.Move.from_uci(uci)
            if i % 2 == 0:
                tokens.append(f"{i//2+1}.")
            tokens.append(b.san(mv))
            b.push(mv)
        self._move_var.set(" ".join(tokens) if tokens else "No moves yet")

    def _save_line(self):
        name = self._name_var.get().strip()
        if not name:
            messagebox.showwarning("No name", "Please give this line a name.")
            return
        if not self._moves:
            messagebox.showwarning("No moves", "Record at least one move first.")
            return
        notes = self._notes_entry.get("1.0","end").strip()
        self._db.add(name, self._colour_var.get(), list(self._moves), notes=notes)
        self._refresh_list()
        self._name_var.set("")
        self._notes_entry.delete("1.0","end")
        messagebox.showinfo("Saved", f"Line '{name}' saved to your repertoire.")

    def _refresh_list(self):
        self._line_list.delete(0,"end")
        for _, l in self._db.filter():
            col_icon = "♙" if l["colour"] == "white" else "♟"
            self._line_list.insert("end", f"{col_icon}  {l['name']}  ({len(l['moves'])} moves)")

    def _load_line(self, _):
        sel = self._line_list.curselection()
        if not sel:
            return
        idx = sel[0]
        l = self._db.lines[idx]
        self._moves = list(l["moves"])
        self._board = chess.Board()
        lm = None
        for uci in self._moves:
            mv = chess.Move.from_uci(uci)
            lm = mv
            self._board.push(mv)
        self.board_widget.set_board(self._board, lm)
        self._update_move_display()

    def _delete_line(self):
        sel = self._line_list.curselection()
        if not sel:
            return
        idx = sel[0]
        name = self._db.lines[idx]["name"]
        if messagebox.askyesno("Delete", f"Delete line '{name}'?"):
            self._db.delete(idx)
            self._refresh_list()

    def _export(self):
        sel = self._line_list.curselection()
        if not sel:
            messagebox.showinfo("Select a line", "Select a line from the list to export.")
            return
        idx = sel[0]
        pgn = self._db.to_pgn(idx)
        path = filedialog.asksaveasfilename(
            defaultextension=".pgn",
            filetypes=[("PGN","*.pgn"),("All","*.*")],
            initialfile=f"{self._db.lines[idx]['name'].replace(' ','_')}.pgn")
        if path:
            with open(path, "w") as f:
                f.write(pgn)


# ══════════════════════════════════════════════════════════════════════
# SESSION SUMMARY DIALOG
# ══════════════════════════════════════════════════════════════════════

class SessionSummaryDialog(tk.Toplevel):
    """
    Pops up after a completed game with accuracy, best/worst move,
    and a Coach Arthur quote spoken aloud.
    """

    GRADE_COLOUR = {
        "Brilliant": "#1BACA6", "Excellent": "#81B64C",
        "Good":      "#B5C43A", "Inaccurate":"#F0C15F",
        "Blunder-prone": "#E84040",
    }

    def __init__(self, master, summary: dict):
        super().__init__(master)
        self.title("Game Summary")
        self.configure(bg=BG2)
        self.resizable(False, False)
        self.grab_set()
        self._summary = summary
        self._build()
        self.update_idletasks()
        px = master.winfo_x() + (master.winfo_width()  - self.winfo_width())  // 2
        py = master.winfo_y() + (master.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{px}+{py}")
        # Speak coach comment (guard: dialog may be closed before speak fires)
        self.after(200, self._speak_safe)

    def _speak_safe(self):
        """Speak only if the dialog window still exists."""
        try:
            if self.winfo_exists():
                self._speak()
        except Exception:
            pass

    def _grade(self, accuracy: float) -> str:
        if accuracy >= 95: return "Brilliant"
        if accuracy >= 85: return "Excellent"
        if accuracy >= 72: return "Good"
        if accuracy >= 55: return "Inaccurate"
        return "Blunder-prone"

    def _build(self):
        s   = self._summary
        acc = s.get("accuracy", 0)
        grade = self._grade(acc)
        gcol  = self.GRADE_COLOUR.get(grade, FG)
        res   = s.get("result","draw").upper()
        res_col = GREEN if res == "WIN" else RED if res == "LOSS" else YELLOW

        # Header
        hdr = tk.Frame(self, bg=BG3)
        hdr.pack(fill="x")
        tk.Label(hdr, text=f"  ♟  {res}", font=("Segoe UI", 20),
                 bg=BG3, fg=res_col).pack(side="left", padx=16, pady=14)
        tk.Label(hdr, text=s.get("opening",""), font=FONT_SMALL,
                 bg=BG3, fg=MUTED).pack(side="right", padx=16)

        # Accuracy ring (drawn on canvas)
        body = tk.Frame(self, bg=BG2)
        body.pack(fill="both", padx=16, pady=12)

        ring = tk.Canvas(body, width=130, height=130, bg=BG2,
                         highlightthickness=0)
        ring.pack(side="left", padx=(0,16))
        self._draw_ring(ring, acc, grade, gcol)

        # Stat grid
        stats = tk.Frame(body, bg=BG2)
        stats.pack(side="left", anchor="n")

        def stat_row(label, value, col=FG):
            r = tk.Frame(stats, bg=BG2)
            r.pack(anchor="w", pady=3)
            tk.Label(r, text=f"{label}:", bg=BG2, fg=FG2,
                     font=FONT_SMALL, width=14, anchor="e").pack(side="left")
            tk.Label(r, text=str(value), bg=BG2, fg=col,
                     font=FONT_BOLD).pack(side="left", padx=6)

        stat_row("Accuracy",    f"{acc}%",            gcol)
        stat_row("Avg CPL",     s.get("avg_cpl","—"),  YELLOW)
        stat_row("Blunders",    s.get("blunders",0),   RED   if s.get("blunders",0) else GREEN)
        stat_row("Mistakes",    s.get("mistakes",0),   YELLOW if s.get("mistakes",0) else GREEN)
        stat_row("Inaccuracies",s.get("inaccuracies",0))
        stat_row("Moves",       s.get("moves",0))

        worst_san = s.get("worst_move_san","—")
        worst_cpl = s.get("worst_cpl",0)
        if worst_san:
            stat_row("Worst move",  f"{worst_san}  (−{worst_cpl} cp)", RED)

        # Coach quote
        quote = self._coach_quote(acc, s.get("blunders",0), s.get("result","draw"))
        quote_frame = tk.Frame(self, bg="#1a2a1a", relief="groove", bd=1)
        quote_frame.pack(fill="x", padx=16, pady=(0,8))
        tk.Label(quote_frame, text="♟  Coach Arthur:", bg="#1a2a1a",
                 fg=GREEN, font=FONT_SMALL).pack(anchor="w", padx=10, pady=(8,2))
        tk.Label(quote_frame, text=quote, bg="#1a2a1a", fg=FG,
                 font=("Segoe UI", 10, "italic"),
                 wraplength=440, justify="left").pack(anchor="w", padx=10, pady=(0,10))

        # Close button
        tk.Button(self, text="Continue", command=self.destroy,
                  bg=ACCENT, fg=BG, font=FONT_BOLD, relief="flat",
                  padx=24, pady=6, cursor="hand2").pack(pady=(0,14))

    def _draw_ring(self, canvas, acc, grade, colour):
        """Draw a circular accuracy gauge."""
        cx, cy, r = 65, 65, 52
        canvas.create_oval(cx-r, cy-r, cx+r, cy+r,
                           outline=BG3, width=12, fill="")
        if acc > 0:
            import math
            extent = -acc / 100 * 360
            canvas.create_arc(cx-r, cy-r, cx+r, cy+r,
                              start=90, extent=extent,
                              outline=colour, width=12,
                              style="arc")
        canvas.create_text(cx, cy-10, text=f"{acc}%",
                           font=("Segoe UI", 18), fill=colour)
        canvas.create_text(cx, cy+14, text=grade,
                           font=("Segoe UI", 9, "italic"), fill=MUTED)

    def _coach_quote(self, accuracy: float, blunders: int, result: str) -> str:
        if accuracy >= 90:
            return random.choice([
                "That was an outstanding game. You played with real precision — I am proud of you.",
                "Excellent chess. Your calculation was sharp and your decisions were sound.",
                "That is the kind of game you want to remember. Very well played.",
            ])
        elif accuracy >= 75:
            return random.choice([
                "A solid performance. A few imprecisions here and there, but you played well overall.",
                "Good game. You kept control and made mostly sensible decisions.",
                "That's a respectable result. Review the moments where you slipped — there are lessons there.",
            ])
        elif blunders >= 3:
            return random.choice([
                "A tough game — those blunders cost you dearly. Slow down and ask yourself: what can my opponent do?",
                "Three or more blunders is a signal to slow down and calculate more carefully.",
                "Chess punishes inattention. Study those blundering moments — they are where you will improve most.",
            ])
        elif result == "loss":
            return random.choice([
                "A loss stings, but every defeat is a teacher. Find the moment the game turned and study it.",
                "Don't be discouraged. Even the world champions lose games. What matters is what you learn.",
                "Review this game carefully. The answer to why you lost is in there.",
            ])
        else:
            return random.choice([
                "A mixed performance. Some fine moments, some slip-ups. That is chess — keep studying.",
                "You played some good moves but also left some on the board. Keep practising.",
                "There is progress here, even if it does not feel that way. Keep showing up.",
            ])

    def _speak(self):
        try:
            coach = get_voice_coach()
            quote = self._summary.get("_quote_for_speech", "")
            if not quote:
                quote = self._coach_quote(
                    self._summary.get("accuracy",0),
                    self._summary.get("blunders",0),
                    self._summary.get("result","draw"),
                )
            coach.speak(quote)
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════
# ENDGAME TRAINER TAB
# ══════════════════════════════════════════════════════════════════════

class EndgameTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        from features import ENDGAME_POSITIONS, ENDGAME_CATEGORIES
        self._positions   = ENDGAME_POSITIONS
        self._categories  = ENDGAME_CATEGORIES
        self._current     = None
        self._board       = chess.Board()
        self._solved      = False
        self._move_idx    = 0
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="♔  Endgame Trainer", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Next Position", command=self._next,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Show Solution", command=self._show_solution,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Hint", command=self._hint,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")

        self._title_var = tk.StringVar(value="Select a category and press Next Position")
        tk.Label(board_col, textvariable=self._title_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_col, on_move=self._player_moved)
        self.board_widget.pack()

        self._feedback_var = tk.StringVar(value="")
        tk.Label(board_col, textvariable=self._feedback_var,
                 bg=BG, fg=FG, font=("Segoe UI", 10, "italic"),
                 wraplength=576).pack(anchor="w", padx=4, pady=4)

        # Right panel
        right = tk.Frame(main, bg=BG2, width=280)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Category filter
        flt = tk.LabelFrame(right, text="Category", bg=BG2, fg=ACCENT,
                             font=FONT_SMALL, bd=1, relief="groove")
        flt.pack(fill="x", padx=8, pady=8)
        self._cat_var = tk.StringVar(value="All")
        from features import ENDGAME_CATEGORIES
        ttk.Combobox(flt, textvariable=self._cat_var,
                     values=["All"] + ENDGAME_CATEGORIES,
                     state="readonly", width=22).pack(padx=8, pady=6)

        # Difficulty filter
        tk.Label(flt, text="Difficulty:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(anchor="w", padx=8)
        self._diff_var = tk.StringVar(value="Any")
        ttk.Combobox(flt, textvariable=self._diff_var,
                     values=["Any","1","2","3","4"],
                     state="readonly", width=8).pack(anchor="w", padx=8, pady=(0,6))

        # Key idea panel
        idea_frame = tk.LabelFrame(right, text="Key Idea",
                                   bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                   bd=1, relief="groove")
        idea_frame.pack(fill="x", padx=8, pady=(0,8))
        self._idea_text = scrolledtext.ScrolledText(
            idea_frame, bg=BG3, fg=FG2, font=("Segoe UI", 10, "italic"),
            height=5, wrap="word", relief="flat", state="disabled")
        self._idea_text.pack(fill="x", padx=6, pady=6)

        # Goal panel
        goal_frame = tk.LabelFrame(right, text="Goal",
                                   bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                   bd=1, relief="groove")
        goal_frame.pack(fill="x", padx=8, pady=(0,8))
        self._goal_var = tk.StringVar(value="")
        tk.Label(goal_frame, textvariable=self._goal_var,
                 bg=BG2, fg=FG, font=FONT_SMALL,
                 wraplength=240, justify="left").pack(padx=8, pady=6)

        # Progress
        self._prog_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self._prog_var,
                 bg=BG2, fg=MUTED, font=FONT_SMALL).pack(padx=8)

    def _next(self):
        cat  = self._cat_var.get()
        diff = self._diff_var.get()
        pool = [p for p in self._positions
                if (cat == "All" or p["category"] == cat)
                and (diff == "Any" or str(p["diff"]) == diff)]
        if not pool:
            self._feedback_var.set("No positions match those filters.")
            return
        # Exclude current position if pool is large enough
        if self._current and len(pool) > 1:
            pool = [p for p in pool if p.get("fen") != self._current.get("fen")]
        self._current  = random.choice(pool)
        self._board    = chess.Board(self._current["fen"])
        self._solved   = False
        self._move_idx = 0
        # Flip board so the side to move is at the bottom
        self.board_widget.flipped = (self._board.turn == chess.BLACK)
        self.board_widget.set_board(self._board)
        self.board_widget.draw()   # force immediate redraw
        stars = "★" * self._current["diff"]
        self._title_var.set(f"{self._current['category']}  —  {self._current['title']}  {stars}")
        self._goal_var.set(self._current["goal"])
        self._feedback_var.set("")
        self._set_idea(self._current["key_idea"])
        self._prog_var.set(f"Move 1 of {len(self._current['solution'])}")
        try:
            get_voice_coach().speak(self._current["key_idea"])
        except Exception:
            pass

    def _hint(self):
        if self._current:
            self._feedback_var.set(f"💡  {self._current['hint']}")
            try:
                get_voice_coach().speak(self._current["hint"])
            except Exception:
                pass

    def _show_solution(self):
        if not self._current:
            return
        b = chess.Board(self._current["fen"])
        tokens = []
        for i, uci in enumerate(self._current["solution"]):
            mv = chess.Move.from_uci(uci)
            if i % 2 == 0:
                tokens.append(f"{b.fullmove_number}.")
            tokens.append(b.san(mv))
            b.push(mv)
        self._feedback_var.set("Solution: " + " ".join(tokens))
        self.board_widget.set_board(b)
        self._solved = True

    def _player_moved(self, move: chess.Move):
        if not self._current or self._solved:
            return
        sol = self._current["solution"]
        if self._move_idx >= len(sol):
            return
        expected = chess.Move.from_uci(sol[self._move_idx])
        if move == expected:
            self._board.push(move)
            self._move_idx += 1
            sound_move()
            if self._move_idx >= len(sol):
                self._solved = True
                self._feedback_var.set("✓  Excellent! You solved it.")
                self._prog_var.set("Complete!")
                try:
                    get_voice_coach().speak("Well done! That is the correct technique.")
                except Exception:
                    pass
            else:
                self._feedback_var.set(f"✓  Good. Keep going.")
                self._prog_var.set(f"Move {self._move_idx + 1} of {len(sol)}")
                # Auto-play opponent's response if next move is opponent
                if self._move_idx < len(sol):
                    opp_uci  = sol[self._move_idx]
                    opp_move = chess.Move.from_uci(opp_uci)
                    if opp_move in self._board.legal_moves:
                        self._board.push(opp_move)
                        self._move_idx += 1
                        self.board_widget.set_board(self._board, opp_move)
                        self._prog_var.set(f"Move {self._move_idx + 1} of {len(sol)}")
        else:
            san = self._board.san(expected)
            self._board = chess.Board(self._current["fen"])
            for uci in sol[:self._move_idx]:
                self._board.push(chess.Move.from_uci(uci))
            self.board_widget.set_board(self._board)
            self._move_idx = 0
            sound_capture()
            self._feedback_var.set(f"✗  Not quite. Try again — hint: {self._current['hint']}")
            try:
                get_voice_coach().speak("Not quite. Have another look at the position.")
            except Exception:
                pass

    def _set_idea(self, text: str):
        self._idea_text.config(state="normal")
        self._idea_text.delete("1.0","end")
        self._idea_text.insert("end", text)
        self._idea_text.config(state="disabled")


# ══════════════════════════════════════════════════════════════════════
# SPACED REPETITION TAB
# ══════════════════════════════════════════════════════════════════════

class SpacedRepTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        from features import MistakeDB
        self._db      = MistakeDB()
        self._queue   = []
        self._current = None
        self._board   = chess.Board()
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="🔁  Mistake Trainer", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Start Review", command=self._start,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")

        self._prompt_var = tk.StringVar(value="Press Start Review to begin")
        tk.Label(board_col, textvariable=self._prompt_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD,
                 wraplength=580).pack(anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_col, on_move=self._player_moved)
        self.board_widget.pack()

        self._result_var = tk.StringVar(value="")
        self._result_lbl = tk.Label(board_col, textvariable=self._result_var,
                                    bg=BG, fg=FG,
                                    font=("Segoe UI", 11, "italic"),
                                    wraplength=580)
        self._result_lbl.pack(anchor="w", padx=4, pady=4)

        # Right panel
        right = tk.Frame(main, bg=BG2, width=280)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Stats
        stats_frame = tk.LabelFrame(right, text="Review Queue",
                                    bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                    bd=1, relief="groove")
        stats_frame.pack(fill="x", padx=8, pady=8)
        self._due_var   = tk.StringVar(value="—")
        self._total_var = tk.StringVar(value="—")
        for label, var in [("Due today:", self._due_var), ("Total saved:", self._total_var)]:
            row = tk.Frame(stats_frame, bg=BG2)
            row.pack(fill="x", padx=8, pady=3)
            tk.Label(row, text=label, bg=BG2, fg=FG2,
                     font=FONT_SMALL, width=12, anchor="w").pack(side="left")
            tk.Label(row, textvariable=var, bg=BG2, fg=ACCENT,
                     font=FONT_BOLD).pack(side="left")

        # Context
        ctx = tk.LabelFrame(right, text="Position context",
                            bg=BG2, fg=ACCENT, font=FONT_SMALL,
                            bd=1, relief="groove")
        ctx.pack(fill="x", padx=8, pady=(0,8))
        self._ctx_var = tk.StringVar(value="")
        tk.Label(ctx, textvariable=self._ctx_var,
                 bg=BG2, fg=FG2, font=FONT_SMALL,
                 wraplength=240, justify="left").pack(padx=8, pady=6)

        # How it works
        help_frame = tk.LabelFrame(right, text="How it works",
                                   bg=BG2, fg=MUTED, font=FONT_SMALL,
                                   bd=1, relief="groove")
        help_frame.pack(fill="x", padx=8, pady=(0,8))
        tk.Label(help_frame,
                 text="Every time you blunder in a Coach or Play game, that position is saved here.\n\n"
                      "Positions you got wrong recently come back sooner. "
                      "Positions you keep getting right space out to every few days.\n\n"
                      "This is the same system top players use to internalise patterns.",
                 bg=BG2, fg=MUTED, font=("Segoe UI", 9),
                 wraplength=240, justify="left").pack(padx=8, pady=6)

        self._refresh_stats()

    def _refresh_stats(self):
        from features import MistakeDB
        self._db = MistakeDB()
        self._due_var.set(str(self._db.due_count()))
        self._total_var.set(str(self._db.total()))

    def _start(self):
        self._refresh_stats()
        self._queue = list(self._db.due_today())
        random.shuffle(self._queue)
        if not self._queue:
            self._prompt_var.set("Nothing due for review today! Come back tomorrow, or play more games to add mistakes.")
            self._result_var.set("")
            return
        self._next_item()

    def _next_item(self):
        if not self._queue:
            self._prompt_var.set(f"✓  Review complete! All {self._db.due_count() + len(self._queue)} positions done for today.")
            self._result_var.set("")
            self._board = chess.Board()
            self.board_widget.set_board(self._board)
            self._refresh_stats()
            try:
                get_voice_coach().speak("Well done — review complete for today. Come back tomorrow for the next session.")
            except Exception:
                pass
            return
        self._current = self._queue.pop(0)
        try:
            self._board = chess.Board(self._current["fen"])
        except Exception:
            self._next_item()
            return
        side = "White" if self._board.turn == chess.WHITE else "Black"
        quality = self._current.get("quality","blunder")
        self.board_widget.flipped = (self._board.turn == chess.BLACK)
        self.board_widget.set_board(self._board)
        # queue was already popped, so len(self._queue) is remaining-after-this-one
        remaining_total = len(self._queue) + 1
        self._prompt_var.set(
            f"{side} to move — find the best move  "
            f"({remaining_total} position{'s' if remaining_total!=1 else ''} remaining)")
        self._result_var.set("")
        ctx = []
        if self._current.get("opening"):
            ctx.append(f"Opening: {self._current['opening']}")
        ctx.append(f"You previously played: {self._current.get('move','?')}")
        ctx.append(f"This was a {quality}.")
        self._ctx_var.set("\n".join(ctx))
        try:
            get_voice_coach().speak("Find the best move in this position.")
        except Exception:
            pass

    def _player_moved(self, move: chess.Move):
        if not self._current:
            return
        best = chess.Move.from_uci(self._current["best"])
        idx  = self._db.find_idx(self._current["fen"], self._current["best"])
        if move == best:
            if idx >= 0:
                self._db.record_answer(idx, correct=True)
            sound_move()
            self._result_var.set("✓  Correct! That is the move.")
            self._result_lbl.config(fg=GREEN)
            try:
                get_voice_coach().speak("Correct — well remembered.")
            except Exception:
                pass
            self.after(1400, self._next_item)
        else:
            if idx >= 0:
                self._db.record_answer(idx, correct=False)
            sound_capture()
            best_san = self._board.san(best) if best in self._board.legal_moves else self._current["best"]
            self._result_var.set(f"✗  Not quite. The correct move was {best_san}. Position reset.")
            self._result_lbl.config(fg=RED)
            try:
                get_voice_coach().speak(f"Not quite. The move was {best_san}. This position will come back sooner.")
            except Exception:
                pass
            # Revert
            self._board = chess.Board(self._current["fen"])
            self.board_widget.set_board(self._board)
            self.after(2200, self._next_item)


# ══════════════════════════════════════════════════════════════════════
# PLAYER PROFILE TAB
# ══════════════════════════════════════════════════════════════════════

class ProfileTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="👤  Player Profile", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Refresh", command=self._refresh,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)

        self._body = tk.Frame(self, bg=BG)
        self._body.pack(fill="both", expand=True, padx=12, pady=8)
        self._refresh()

    def _refresh(self):
        for w in self._body.winfo_children():
            w.destroy()
        from features import PlayerProfile
        profile = PlayerProfile()
        s = profile.stats.summary()

        if not s:
            tk.Label(self._body,
                     text="No games recorded yet.\n\nPlay some games in the ♟ Play or 🎓 Coach tabs\n"
                          "to generate your player profile.",
                     bg=BG, fg=MUTED, font=("Segoe UI", 12),
                     justify="center").pack(expand=True)
            return

        # Rating card at top
        rating = profile.estimated_rating()
        top = tk.Frame(self._body, bg=BG3)
        top.pack(fill="x", pady=(0,12))
        tk.Label(top, text=f"  ♟  Estimated Rating", bg=BG3, fg=FG2,
                 font=("Segoe UI", 11)).pack(side="left", padx=16, pady=12)
        rating_col = GREEN if rating >= 1500 else YELLOW if rating >= 1000 else RED
        tk.Label(top, text=str(rating), bg=BG3, fg=rating_col,
                 font=("Segoe UI", 28)).pack(side="right", padx=16)

        # Two-column layout
        cols = tk.Frame(self._body, bg=BG)
        cols.pack(fill="both", expand=True)

        left_col  = tk.Frame(cols, bg=BG)
        right_col = tk.Frame(cols, bg=BG)
        left_col.pack(side="left", fill="both", expand=True, padx=(0,8))
        right_col.pack(side="left", fill="both", expand=True)

        # ── Left: stats ──────────────────────────────────────────────
        def section(parent, title):
            f = tk.LabelFrame(parent, text=title, bg=BG2, fg=ACCENT,
                              font=FONT_SMALL, bd=1, relief="groove")
            f.pack(fill="x", pady=(0,8))
            return f

        def stat_row(parent, label, value, col=FG):
            r = tk.Frame(parent, bg=BG2)
            r.pack(fill="x", padx=8, pady=3)
            tk.Label(r, text=label, bg=BG2, fg=FG2,
                     font=FONT_SMALL, width=18, anchor="w").pack(side="left")
            tk.Label(r, text=str(value), bg=BG2, fg=col,
                     font=FONT_BOLD).pack(side="left")

        perf = section(left_col, "Performance")
        stat_row(perf, "Games played",   s["games"])
        stat_row(perf, "Win rate",       f"{s['win_rate']}%",    GREEN)
        stat_row(perf, "W / D / L",      f"{s['wins']} / {s['draws']} / {s['losses']}")
        stat_row(perf, "Best accuracy",  f"{s['best_accuracy']}%", ACCENT)
        stat_row(perf, "Avg accuracy",   f"{s['avg_accuracy']}%",  ACCENT)
        stat_row(perf, "Avg CPL",        s["avg_cpl"],             YELLOW)
        stat_row(perf, "Avg blunders",   s["avg_blunders"],        RED   if s["avg_blunders"] > 1 else GREEN)

        trend_col = GREEN if s.get("trend",0) >= 0 else RED
        trend_str = f"↑ +{s['trend']:.1f}%" if s.get("trend",0) >= 0 else f"↓ {s['trend']:.1f}%"
        stat_row(perf, "Accuracy trend", trend_str, trend_col)

        openings_frame = section(left_col, "Most played openings")
        for line in profile.strongest_openings():
            tk.Label(openings_frame, text=f"  •  {line}", bg=BG2, fg=FG2,
                     font=FONT_SMALL, anchor="w").pack(fill="x", padx=8, pady=2)

        from features import MistakeDB
        mdb = MistakeDB()
        mistakes_frame = section(left_col, "Spaced Repetition")
        stat_row(mistakes_frame, "Total mistakes saved", mdb.total())
        stat_row(mistakes_frame, "Due for review today", mdb.due_count(),
                 RED if mdb.due_count() > 0 else GREEN)

        # ── Right: weakness report ────────────────────────────────────
        weakness_frame = section(right_col, "Coach's Assessment")
        for finding in profile.weakness_report():
            item_frame = tk.Frame(weakness_frame, bg=BG2)
            item_frame.pack(fill="x", padx=8, pady=4)
            tk.Label(item_frame, text="▸", bg=BG2, fg=ACCENT,
                     font=FONT_SMALL).pack(side="left", padx=(0,4))
            tk.Label(item_frame, text=finding, bg=BG2, fg=FG,
                     font=FONT_SMALL, wraplength=320,
                     justify="left", anchor="nw").pack(side="left", fill="x", expand=True)

        # Mini bar chart for accuracy spread
        chart_frame = section(right_col, "Accuracy distribution")
        self._draw_mini_chart(chart_frame, s.get("recent_accuracies",[]))

    def _draw_mini_chart(self, parent, accuracies: list):
        if not accuracies:
            tk.Label(parent, text="No data yet", bg=BG2, fg=MUTED,
                     font=FONT_SMALL).pack(padx=8, pady=8)
            return
        c = tk.Canvas(parent, height=80, bg=BG2, highlightthickness=0)
        c.pack(fill="x", padx=8, pady=6)
        c.update_idletasks()
        w = c.winfo_width() or 280
        n = len(accuracies)
        if n == 0:
            return
        bar_w  = max(4, (w - 16) // n - 2)
        for i, acc in enumerate(accuracies):
            x = 8 + i * (bar_w + 2)
            h = int(acc / 100 * 60)
            col = GREEN if acc >= 80 else YELLOW if acc >= 60 else RED
            c.create_rectangle(x, 70 - h, x + bar_w, 70,
                               fill=col, outline="")
        c.create_line(8, 70, w-8, 70, fill=MUTED, width=1)


# ══════════════════════════════════════════════════════════════════════
# LICHESS GAME IMPORTER TAB
# ══════════════════════════════════════════════════════════════════════

class LichessTab(ttk.Frame):
    """Download and analyse your recent Lichess games."""

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._games      = []
        self._queue      = queue.Queue()
        self._current    = None
        self._pgn_game   = None
        self._node       = None
        self._annotations = []
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="♟  Lichess Importer", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)

        # Username row
        usr_frame = tk.Frame(self, bg=BG2)
        usr_frame.pack(fill="x", padx=8, pady=4)
        tk.Label(usr_frame, text="Lichess username:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(side="left")
        self._user_var = tk.StringVar(value=CFG.get("lichess_username",""))
        tk.Entry(usr_frame, textvariable=self._user_var, bg=BG3, fg=FG,
                 font=FONT_SMALL, relief="flat", insertbackground=FG,
                 width=20).pack(side="left", padx=6)

        self._count_var = tk.StringVar(value="20")
        tk.Label(usr_frame, text="Games:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(side="left")
        ttk.Combobox(usr_frame, textvariable=self._count_var,
                     values=["10","20","50","100"], width=5,
                     state="readonly").pack(side="left", padx=4)

        tk.Button(usr_frame, text="Download", command=self._download,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="left", padx=6)
        tk.Button(usr_frame, text="Analyse selected", command=self._analyse,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="left", padx=4)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        # Left: game list
        list_frame = tk.Frame(main, bg=BG2, width=340)
        list_frame.pack(side="left", fill="y")
        list_frame.pack_propagate(False)

        cols = ("Date","White","Black","Result","Opening")
        self.tree = ttk.Treeview(list_frame, columns=cols,
                                  show="headings", height=30)
        widths = {"Date":90,"White":100,"Black":100,"Result":55,"Opening":130}
        for col in cols:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=widths[col], anchor="center")
        self.tree.pack(fill="both", expand=True, padx=4, pady=4)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        # Right: board + moves
        right = tk.Frame(main, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(8,0))

        board_col = tk.Frame(right, bg=BG)
        board_col.pack(side="left")
        self.board_widget = BoardWidget(board_col)
        self.board_widget.pack()

        nav = tk.Frame(board_col, bg=BG)
        nav.pack(fill="x", pady=4)
        for sym, cmd in [("⟨⟨",self._go_start),("⟨",self._go_back),
                          ("⟩",self._go_fwd),("⟩⟩",self._go_end)]:
            tk.Button(nav, text=sym, command=cmd, bg=BG3, fg=FG,
                      font=FONT_BOLD, relief="flat", padx=12,
                      cursor="hand2").pack(side="left", padx=2)

        info_col = tk.Frame(right, bg=BG2, width=250)
        info_col.pack(side="left", fill="both", expand=True, padx=(8,0))
        info_col.pack_propagate(False)

        self._game_title = tk.Label(info_col, text="Select a game",
                                    bg=BG2, fg=ACCENT, font=FONT_BOLD,
                                    wraplength=230, justify="left")
        self._game_title.pack(padx=8, pady=(12,4), anchor="w")

        self._ann_var = tk.StringVar(value="")
        tk.Label(info_col, textvariable=self._ann_var, bg=BG2, fg=YELLOW,
                 font=FONT_SMALL, wraplength=230, justify="left").pack(
            padx=8, anchor="w")

        tk.Label(info_col, text="Moves:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(8,0))
        self._move_text = scrolledtext.ScrolledText(
            info_col, bg=BG3, fg=FG, font=FONT_MONO,
            height=14, wrap="word", relief="flat", state="disabled")
        self._move_text.pack(fill="both", expand=True, padx=8, pady=4)

        self._status_var = tk.StringVar(value="Enter your Lichess username above and press Download")
        tk.Label(self, textvariable=self._status_var, bg=BG, fg=MUTED,
                 font=FONT_SMALL).pack(pady=4)

    # ── Download ─────────────────────────────────────────────────────

    def _download(self):
        username = self._user_var.get().strip()
        if not username:
            messagebox.showwarning("No username", "Enter your Lichess username first.")
            return
        CFG["lichess_username"] = username
        save_config(CFG)
        count = int(self._count_var.get())
        self._status_var.set(f"Downloading {count} games for {username}…")
        self.tree.delete(*self.tree.get_children())
        threading.Thread(target=self._fetch_games,
                         args=(username, count), daemon=True).start()

    def _fetch_games(self, username: str, count: int):
        try:
            import urllib.request
            url = (f"https://lichess.org/api/games/user/{username}"
                   f"?max={count}&opening=true&pgnInJson=false"
                   f"&clocks=false&evals=false")
            req = urllib.request.Request(url, headers={
                "Accept": "application/x-ndjson",
                "User-Agent": "ChessTrainingSystem/1.0",
            })
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8")
            games = []
            for line in raw.strip().splitlines():
                if line.strip():
                    try:
                        import json
                        games.append(json.loads(line))
                    except Exception:
                        pass
            self._queue.put(("games", games))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "games":
                    self._games = msg[1]
                    self._populate()
                elif msg[0] == "analysis_done":
                    _, anns = msg
                    self._annotations = anns
                    self._display_analysis()
                elif msg[0] == "error":
                    messagebox.showerror("Error", msg[1])
                    self._status_var.set("Error — check username and internet connection.")
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _populate(self):
        self.tree.delete(*self.tree.get_children())
        for g in self._games:
            players = g.get("players", {})
            white   = players.get("white",{}).get("user",{}).get("name","?")
            black   = players.get("black",{}).get("user",{}).get("name","?")
            result  = g.get("winner","draw")
            if result == "white":   result = "1-0"
            elif result == "black": result = "0-1"
            else:                   result = "½-½"
            opening = g.get("opening",{}).get("name","?")[:22] if g.get("opening") else "?"
            date    = g.get("createdAt","")
            if date:
                import datetime
                try:
                    date = datetime.datetime.fromtimestamp(date/1000).strftime("%Y-%m-%d")
                except Exception:
                    date = str(date)[:10]
            self.tree.insert("", "end", values=(date, white, black, result, opening))
        self._status_var.set(f"Downloaded {len(self._games)} games.")

    def _on_select(self, _):
        sel = self.tree.selection()
        if not sel: return
        idx = self.tree.index(sel[0])
        if idx >= len(self._games): return
        self._current  = self._games[idx]
        pgn_text = self._current.get("pgn","")
        if not pgn_text:
            self._ann_var.set("No PGN available for this game.")
            return
        import chess.pgn, io
        self._pgn_game = chess.pgn.read_game(io.StringIO(pgn_text))
        self._node     = self._pgn_game
        self._annotations = []
        g = self._current
        players = g.get("players",{})
        white   = players.get("white",{}).get("user",{}).get("name","?")
        black   = players.get("black",{}).get("user",{}).get("name","?")
        self._game_title.config(text=f"{white}  vs  {black}")
        self._ann_var.set("")
        self._update_board()
        self._update_moves()

    def _update_board(self):
        if not self._pgn_game: return
        b   = self._pgn_game.board()
        lm  = None
        node = self._pgn_game
        while node != self._node and node.variations:
            node = node.variations[0]
            lm   = node.move
            b.push(node.move)
        self.board_widget.set_board(b, lm)

    def _update_moves(self):
        if not self._pgn_game: return
        tmp = self._pgn_game.board()
        tokens = []
        for i, mv in enumerate(self._pgn_game.mainline_moves()):
            if i % 2 == 0:
                tokens.append(f"{i//2+1}.")
            tokens.append(tmp.san(mv))
            tmp.push(mv)
        self._move_text.config(state="normal")
        self._move_text.delete("1.0","end")
        self._move_text.insert("end", " ".join(tokens))
        self._move_text.config(state="disabled")

    def _go_start(self):
        if self._pgn_game: self._node = self._pgn_game; self._update_board()
    def _go_end(self):
        if self._pgn_game:
            n = self._pgn_game
            while n.variations: n = n.variations[0]
            self._node = n; self._update_board()
    def _go_back(self):
        if self._node and self._node.parent:
            self._node = self._node.parent; self._update_board()
    def _go_fwd(self):
        if self._node and self._node.variations:
            self._node = self._node.variations[0]; self._update_board()

    def _analyse(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select a game", "Select a game from the list first.")
            return
        idx = self.tree.index(sel[0])
        if idx >= len(self._games): return
        pgn_text = self._games[idx].get("pgn","")
        if not pgn_text: return
        self._status_var.set("Analysing with Stockfish… this may take a minute.")
        threading.Thread(target=self._run_analysis,
                         args=(pgn_text,), daemon=True).start()

    def _run_analysis(self, pgn_text: str):
        try:
            import chess.pgn, io
            from engine import StockfishEngine
            from classifier import annotate_game
            game = chess.pgn.read_game(io.StringIO(pgn_text))
            path = CFG.get("stockfish_path","").strip() or "stockfish"
            with StockfishEngine(path=path) as eng:
                anns = annotate_game(game, eng, depth=16)
            self._queue.put(("analysis_done", anns))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _display_analysis(self):
        if not self._annotations: return
        from classifier import MoveQuality
        blunders = sum(1 for a in self._annotations if a.quality == MoveQuality.BLUNDER)
        mistakes = sum(1 for a in self._annotations if a.quality == MoveQuality.MISTAKE)
        cpls     = [a.centipawn_loss for a in self._annotations]
        avg_cpl  = sum(cpls)/len(cpls) if cpls else 0
        import math
        accuracy = max(0, 103.1668 * math.exp(-0.04354 * avg_cpl) - 3.1669)
        self._ann_var.set(
            f"Accuracy: {accuracy:.1f}%   Avg CPL: {avg_cpl:.1f}   "
            f"Blunders: {blunders}   Mistakes: {mistakes}"
        )
        self._status_var.set("Analysis complete. Click moves to step through.")


# ══════════════════════════════════════════════════════════════════════
# OPENING PRACTICE TAB
# ══════════════════════════════════════════════════════════════════════

class OpeningPracticeTab(ttk.Frame):
    """Play your chosen opening against the engine — engine plays the opponent."""

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._queue           = queue.Queue()
        self._engine_thinking = False
        self._think_started   = 0.0
        self._board           = chess.Board()
        self._opening_moves:  list = []    # UCI moves of chosen line
        self._move_idx:       int  = 0     # how far through the opening
        self._in_opening:     bool = True
        self._player_colour:  chess.Color = chess.WHITE
        self._build()
        _safe_after(self, 100, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="📖  Opening Practice", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="▶  Start", command=self._start,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="⟳  Reset", command=self._reset,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")

        self._phase_var = tk.StringVar(value="Choose an opening and press Start")
        tk.Label(board_col, textvariable=self._phase_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_col, on_move=self._player_moved)
        self.board_widget.pack()
        self._feedback_var = tk.StringVar(value="")
        tk.Label(board_col, textvariable=self._feedback_var,
                 bg=BG, fg=FG, font=("Segoe UI",10,"italic"),
                 wraplength=576).pack(anchor="w", padx=4, pady=4)

        right = tk.Frame(main, bg=BG2, width=300)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Opening selector from built-in book + repertoire
        sel_frame = tk.LabelFrame(right, text="Choose opening",
                                  bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                  bd=1, relief="groove")
        sel_frame.pack(fill="x", padx=8, pady=8)

        tk.Label(sel_frame, text="Your colour:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=0, column=0, padx=6, pady=4, sticky="w")
        self._colour_var = tk.StringVar(value="white")
        ttk.Combobox(sel_frame, textvariable=self._colour_var,
                     values=["white","black"], width=8,
                     state="readonly").grid(row=0, column=1, padx=6)

        tk.Label(sel_frame, text="Opening:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=1, column=0, padx=6, sticky="w")
        from opening_trainer import OpeningTrainer
        self._trainer = OpeningTrainer()
        opening_names = [f"[{l.eco}] {l.name}" for l in self._trainer.lines]
        self._opening_var = tk.StringVar(value=opening_names[0] if opening_names else "")
        self._opening_cb  = ttk.Combobox(sel_frame, textvariable=self._opening_var,
                                          values=opening_names, width=26,
                                          state="readonly")
        self._opening_cb.grid(row=1, column=1, padx=6, pady=4)

        tk.Label(sel_frame, text="Engine depth:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=2, column=0, padx=6, sticky="w")
        self._depth_var = tk.IntVar(value=14)
        tk.Scale(sel_frame, from_=5, to=20, orient="horizontal",
                 variable=self._depth_var, bg=BG2, fg=FG,
                 highlightthickness=0, troughcolor=BG3,
                 length=120).grid(row=2, column=1, padx=6)

        # Theory panel — shows opening moves before play
        theory_frame = tk.LabelFrame(right, text="Opening Theory",
                                     bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                     bd=1, relief="groove")
        theory_frame.pack(fill="x", padx=8, pady=(0,4))
        self._theory_text = scrolledtext.ScrolledText(
            theory_frame, bg=BG3, fg=ACCENT,
            font=FONT_MONO, height=4, wrap="word",
            relief="flat", state="disabled")
        self._theory_text.pack(fill="x", padx=6, pady=4)

        # Watch mode button
        tk.Button(right, text="👁  Watch Opening",
                  command=self._watch_opening,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(fill="x", padx=8, pady=(0,4))

        # Move list
        tk.Label(right, text="Moves played:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(4,0))
        self._move_text = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG, font=FONT_MONO,
            height=6, wrap="word", relief="flat", state="disabled")
        self._move_text.pack(fill="x", padx=8, pady=4)

        # Thinking bar
        self._thinking_bar = ThinkingBar(right)
        self._thinking_bar.pack(fill="x", padx=8, pady=(0,4))
        self._status_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self._status_var,
                 bg=BG2, fg=YELLOW, font=FONT_SMALL).pack(padx=8)
        self._watch_id = None

    def _start(self):
        self._reset()
        # Load selected opening moves
        sel_name   = self._opening_var.get()
        self._player_colour = (chess.WHITE if self._colour_var.get()=="white"
                               else chess.BLACK)
        self.board_widget.flipped = (self._player_colour == chess.BLACK)
        matching = [l for l in self._trainer.lines
                    if f"[{l.eco}] {l.name}" == sel_name]
        if matching:
            self._opening_moves = list(matching[0].moves)
        else:
            self._opening_moves = []
        self._in_opening   = True
        self._move_idx     = 0
        phase_name = sel_name.split("] ")[-1] if "]" in sel_name else sel_name
        self._phase_var.set(f"Opening: {phase_name}")
        self._status_var.set("Your move!" if self._player_colour == chess.WHITE
                             else "Engine is playing first…")
        # Show theory moves
        self._show_theory()
        # If player is Black, engine plays first move
        if self._player_colour == chess.BLACK:
            self.after(300, self._engine_move)

    def _show_theory(self):
        """Display the full opening line in the theory panel."""
        if not self._opening_moves:
            return
        tmp = chess.Board()
        tokens = []
        for i, uci in enumerate(self._opening_moves):
            mv = chess.Move.from_uci(uci)
            if i % 2 == 0:
                tokens.append(f"{tmp.fullmove_number}.")
            try:
                tokens.append(tmp.san(mv))
            except Exception:
                tokens.append(uci)
            tmp.push(mv)
        self._theory_text.config(state="normal")
        self._theory_text.delete("1.0", "end")
        self._theory_text.insert("end", " ".join(tokens))
        self._theory_text.config(state="disabled")

    def _watch_opening(self):
        """Auto-play the full opening theory line."""
        if not self._opening_moves:
            self._status_var.set("Choose an opening and press Start first.")
            return
        # Cancel any running watch
        if self._watch_id:
            try: self.after_cancel(self._watch_id)
            except Exception: pass
        self._reset()
        self._phase_var.set("Watching opening theory…")
        self._status_var.set("Auto-playing — observe the moves")
        self._watch_step(0)

    def _watch_step(self, idx):
        if idx >= len(self._opening_moves):
            self._status_var.set("Theory complete — press Start to practise it")
            return
        uci = self._opening_moves[idx]
        mv  = chess.Move.from_uci(uci)
        if mv in self._board.legal_moves:
            self._board.push(mv)
            self._move_idx = idx + 1
            self.board_widget.set_board(self._board, mv, animate=True)
            sound_move()
            self._update_moves()
        self._watch_id = self.after(900, lambda: self._watch_step(idx + 1))

    def _reset(self):
        self._board        = chess.Board()
        self._move_idx     = 0
        self._in_opening   = True
        self._engine_thinking = False
        self.board_widget.set_board(self._board)
        self._feedback_var.set("")
        self._update_moves()

    def _player_moved(self, move: chess.Move):
        if self._engine_thinking:
            return
        # Check if within opening
        if self._in_opening and self._move_idx < len(self._opening_moves):
            expected = chess.Move.from_uci(self._opening_moves[self._move_idx])
            if move == expected:
                self._move_idx += 1
                self._feedback_var.set("✓  Correct opening move!")
            else:
                board_tmp = chess.Board()
                for uci in self._opening_moves[:self._move_idx]:
                    board_tmp.push(chess.Move.from_uci(uci))
                exp_san = board_tmp.san(expected)
                self._feedback_var.set(
                    f"That is a deviation. Theory here is {exp_san} — "
                    f"but let's keep playing and see what happens.")
                self._in_opening = False
        else:
            self._in_opening = False
            self._feedback_var.set("")

        # Push player move so engine sees the correct position
        self._board.push(move)

        remaining = len(self._opening_moves) - self._move_idx
        if self._in_opening and remaining > 0:
            phase = f"Still in opening — {remaining} theory moves left"
        else:
            phase = "Out of opening — play your best!"
        self._phase_var.set(phase)
        self._update_moves()
        sound_move()

        if not self._board.is_game_over():
            sf = CFG.get("stockfish_path","").strip()
            if not sf:
                self._status_var.set("⚠  Set Stockfish path in ⚙ Settings")
                return
            self._engine_thinking = True
            self._think_started   = _time.time()
            self._status_var.set("Engine thinking…")
            self._thinking_bar.start(1.0)
            threading.Thread(target=self._engine_think, daemon=True).start()

    def _engine_think(self):
        try:
            from engine import StockfishEngine
            path = CFG.get("stockfish_path","").strip() or "stockfish"
            b    = self._board.copy()
            # In opening: play the book move if available
            if (self._in_opening and self._move_idx < len(self._opening_moves)):
                uci  = self._opening_moves[self._move_idx]
                move = chess.Move.from_uci(uci)
                if move in b.legal_moves:
                    self._queue.put(("engine_book", move))
                    return
            with StockfishEngine(path=path) as eng:
                move = eng.best_move(b, time_limit=1.0)
            self._queue.put(("engine_free", move))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _engine_move(self):
        if self._engine_thinking:
            return
        sf = CFG.get("stockfish_path","").strip()
        if not sf:
            self._status_var.set("⚠  Set Stockfish path in ⚙ Settings first")
            return
        self._engine_thinking = True
        self._think_started   = _time.time()
        self._status_var.set("Engine thinking…")
        self._thinking_bar.start(1.0)
        threading.Thread(target=self._engine_think, daemon=True).start()

    def _poll(self):
        # Watchdog: reset if engine stuck > 8s
        if self._engine_thinking and self._think_started:
            if _time.time() - self._think_started > 8.0:
                self._engine_thinking = False
                self._think_started   = 0.0
                self._thinking_bar.stop()
                self._status_var.set("Engine took too long — retrying…")
                self.after(400, self._engine_move)
        try:
            while True:
                msg  = self._queue.get_nowait()
                kind = msg[0]
                if kind in ("engine_book","engine_free"):
                    move = msg[1]
                    if move and move in self._board.legal_moves:
                        is_book = (kind == "engine_book")
                        self._board.push(move)
                        self._board_push_display(move, is_book)
                        if kind == "engine_book":
                            self._move_idx += 1
                    self._engine_thinking = False
                    self._thinking_bar.stop()
                    self._update_moves()
                    turn = "White" if self._board.turn == chess.WHITE else "Black"
                    self._status_var.set(
                        "Your move!" if self._board.turn == self._player_colour
                        else f"{turn} thinking…")
                elif kind == "error":
                    self._engine_thinking = False
                    self._thinking_bar.stop()
                    self._status_var.set("Engine error — check ⚙ Settings")
        except queue.Empty:
            pass
        _safe_after(self, 100, self._poll)

    def _board_push_display(self, move: chess.Move, is_book: bool):
        self.board_widget.set_board(self._board, move, animate=True)
        if is_book:
            self._feedback_var.set("Engine plays the book move.")
        else:
            remaining = len(self._opening_moves) - self._move_idx
            phase = (f"Opening — {remaining} theory moves left"
                     if self._in_opening and remaining > 0
                     else "Engine is out of book — playing freely")
            self._phase_var.set(phase)

    def _update_moves(self):
        tmp = chess.Board()
        tokens = []
        for i, mv in enumerate(self._board.move_stack):
            if i % 2 == 0:
                tokens.append(f"{i//2+1}.")
            tokens.append(tmp.san(mv))
            tmp.push(mv)
        self._move_text.config(state="normal")
        self._move_text.delete("1.0","end")
        self._move_text.insert("end", " ".join(tokens))
        self._move_text.config(state="disabled")
        self._move_text.see("end")


# ══════════════════════════════════════════════════════════════════════
# TOURNAMENT MODE TAB
# ══════════════════════════════════════════════════════════════════════

class TournamentTab(ttk.Frame):
    OPPONENTS = [
        {"name": "Novice",       "skill": 1,  "elo": 800},
        {"name": "Club Player",  "skill": 8,  "elo": 1400},
        {"name": "Intermediate", "skill": 14, "elo": 1800},
        {"name": "Advanced",     "skill": 20, "elo": 2200},
    ]

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._queue           = queue.Queue()
        self._engine_thinking = False
        self._board           = chess.Board()
        self._results: list   = []          # (opponent_name, result)
        self._current_opp_idx = 0
        self._player_colour   = chess.WHITE
        self._tournament_on   = False
        self._build()
        _safe_after(self, 100, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="🏆  Tournament Mode", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Start Tournament", command=self._start,
                  bg=ACCENT, fg=BG, font=FONT_BOLD, relief="flat",
                  padx=12, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")

        self._phase_var = tk.StringVar(value="Press Start Tournament to begin")
        tk.Label(board_col, textvariable=self._phase_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_col, on_move=self._human_moved)
        self.board_widget.pack()

        status_row = tk.Frame(board_col, bg=BG)
        status_row.pack(fill="x", pady=4)
        self._status_var = tk.StringVar(value="")
        tk.Label(status_row, textvariable=self._status_var,
                 bg=BG, fg=YELLOW, font=FONT_SMALL).pack(side="left", padx=4)
        self._thinking_bar = ThinkingBar(board_col)
        self._thinking_bar.pack(fill="x")

        right = tk.Frame(main, bg=BG2, width=280)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Standings table
        standings_frame = tk.LabelFrame(right, text="Standings",
                                        bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                        bd=1, relief="groove")
        standings_frame.pack(fill="x", padx=8, pady=8)

        cols = ("Opponent","Elo","Result","Points")
        self.standings = ttk.Treeview(standings_frame, columns=cols,
                                       show="headings", height=5)
        ws = {"Opponent":100,"Elo":50,"Result":60,"Points":55}
        for col in cols:
            self.standings.heading(col, text=col)
            self.standings.column(col, width=ws[col], anchor="center")
        self.standings.pack(fill="x", padx=4, pady=4)

        # Points summary
        self._points_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self._points_var,
                 bg=BG2, fg=FG, font=FONT_BOLD).pack(padx=8, pady=4)

        # Trophy area
        self._trophy_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self._trophy_var,
                 bg=BG2, fg=YELLOW, font=("Segoe UI", 28)).pack(pady=8)

        # Move list
        tk.Label(right, text="Current game moves:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8)
        self._move_text = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG, font=FONT_MONO,
            height=8, wrap="word", relief="flat", state="disabled")
        self._move_text.pack(fill="both", expand=True, padx=8, pady=4)

    # ── Tournament control ────────────────────────────────────────────

    def _start(self):
        self._results         = []
        self._current_opp_idx = 0
        self._tournament_on   = True
        self._trophy_var.set("")
        self._refresh_standings()
        self._start_game(0)

    def _start_game(self, opp_idx: int):
        self._current_opp_idx = opp_idx
        self._board           = chess.Board()
        self._player_colour   = chess.WHITE if opp_idx % 2 == 0 else chess.BLACK
        self.board_widget.flipped = (self._player_colour == chess.BLACK)
        self.board_widget.set_board(self._board)
        self._engine_thinking  = False
        opp = self.OPPONENTS[opp_idx]
        self._phase_var.set(f"Game {opp_idx+1}/4  —  vs {opp['name']} ({opp['elo']} Elo)")
        col_str = "White" if self._player_colour == chess.WHITE else "Black"
        self._status_var.set(f"You play {col_str}")
        self._update_moves()
        if self._player_colour == chess.BLACK:
            self.after(400, self._engine_think_start)

    def _human_moved(self, move: chess.Move):
        if self._engine_thinking or not self._tournament_on:
            return
        # Keep self._board in sync — engine reads this
        self._board.push(move)
        b = self._board
        # Update board widget to show current state with last move highlighted
        self.board_widget.set_board(b, move)
        if b.is_checkmate():     sound_end()
        elif b.is_check():       sound_check()
        elif b.is_capture(move): sound_capture()
        else:                    sound_move()
        self._update_moves()
        if b.is_game_over():
            self.after(400, lambda: self._game_over(b.copy()))
            return
        self._engine_thinking = True
        self._thinking_bar.start(1.0)
        self._status_var.set("Engine thinking…")
        threading.Thread(target=self._engine_think, daemon=True).start()

    def _engine_think_start(self):
        self._engine_thinking = True
        self._thinking_bar.start(1.0)
        threading.Thread(target=self._engine_think, daemon=True).start()

    def _engine_think(self):
        try:
            from engine import StockfishEngine
            path  = CFG.get("stockfish_path","").strip() or "stockfish"
            skill = self.OPPONENTS[self._current_opp_idx]["skill"]
            b     = self._board.copy()
            eng   = StockfishEngine(path=path)
            eng.open()
            try:
                eng._engine.configure({"Skill Level": skill})
            except Exception:
                pass
            move = eng.best_move(b, time_limit=1.0)
            eng.close()
            self._queue.put(("engine_move", move))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _game_over(self, board: chess.Board):
        opp = self.OPPONENTS[self._current_opp_idx]
        result = board.result()
        if result == "1-0":
            outcome = "win" if self._player_colour == chess.WHITE else "loss"
        elif result == "0-1":
            outcome = "loss" if self._player_colour == chess.WHITE else "win"
        else:
            outcome = "draw"
        points = {"win":1.0,"draw":0.5,"loss":0.0}[outcome]
        self._results.append({"opp": opp["name"], "elo": opp["elo"],
                               "result": outcome, "points": points})
        self._refresh_standings()
        next_idx = self._current_opp_idx + 1
        if next_idx < len(self.OPPONENTS):
            self._phase_var.set(f"Game {self._current_opp_idx+1} done — {outcome.upper()}! Next up: {self.OPPONENTS[next_idx]['name']}")
            self.after(2000, lambda: self._start_game(next_idx))
        else:
            self._finish_tournament()

    def _finish_tournament(self):
        self._tournament_on = False
        total = sum(r["points"] for r in self._results)
        max_p = len(self.OPPONENTS)
        pct   = total / max_p
        if pct == 1.0:   trophy = "🥇  Perfect score!"
        elif pct >= 0.75: trophy = "🥈  Strong result!"
        elif pct >= 0.5:  trophy = "🥉  Decent performance."
        else:             trophy = "📚  Keep practising."
        self._trophy_var.set(trophy)
        self._phase_var.set(f"Tournament complete!  {total}/{max_p} points")
        try:
            msg = (f"You scored {total} out of {max_p}. {trophy.split('  ')[-1]}")
            get_voice_coach().speak(msg)
        except Exception:
            pass

    def _refresh_standings(self):
        self.standings.delete(*self.standings.get_children())
        total = 0.0
        for opp in self.OPPONENTS:
            row = next((r for r in self._results if r["opp"] == opp["name"]), None)
            res = row["result"].upper() if row else "—"
            pts = str(row["points"]) if row else "—"
            col = GREEN if res == "WIN" else RED if res == "LOSS" else YELLOW
            iid = self.standings.insert("", "end",
                  values=(opp["name"], opp["elo"], res, pts))
            if row:
                self.standings.tag_configure(res, foreground=col)
                total += row["points"]
        if self._results:
            self._points_var.set(f"Total: {total} / {len(self._results)} played")


    def _update_moves(self):
        tmp = chess.Board()
        tokens = []
        for i, mv in enumerate(self._board.move_stack):
            if i % 2 == 0:
                tokens.append(f"{i//2+1}.")
            tokens.append(tmp.san(mv))
            tmp.push(mv)
        self._move_text.config(state="normal")
        self._move_text.delete("1.0","end")
        self._move_text.insert("end", " ".join(tokens))
        self._move_text.config(state="disabled")
        self._move_text.see("end")

    def _poll(self):
        try:
            while True:
                msg  = self._queue.get_nowait()
                kind = msg[0]
                if kind == "engine_move":
                    move = msg[1]
                    b    = self._board
                    if move and move in b.legal_moves:
                        is_cap = b.is_capture(move)
                        b.push(move)
                        self.board_widget.set_board(b, move, animate=True)
                        if b.is_check(): sound_check()
                        elif is_cap:     sound_capture()
                        else:            sound_move()
                        self._update_moves()
                        if b.is_game_over():
                            self.after(400, lambda bd=b.copy(): self._game_over(bd))
                        else:
                            self._status_var.set("Your move!")
                    self._engine_thinking = False
                    self._thinking_bar.stop()
                elif kind == "error":
                    self._engine_thinking = False
                    self._thinking_bar.stop()
                    self._status_var.set("Engine error — check ⚙ Settings")
        except queue.Empty:
            pass
        _safe_after(self, 100, self._poll)


# ══════════════════════════════════════════════════════════════════════
# ENGINE SELF-PLAY TAB
# ══════════════════════════════════════════════════════════════════════

class SelfPlayTab(ttk.Frame):
    """Watch two engine configurations play each other."""

    SKILL_PRESETS = {"Random (level 0)":0,"Beginner (4)":4,"Club (10)":10,
                     "Advanced (16)":16,"Master (20)":20}

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._queue    = queue.Queue()
        self._board    = chess.Board()
        self._running  = False
        self._paused   = False
        self._delay_ms = 600
        self._after_id = None
        self._build()
        _safe_after(self, 100, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="🤖  Engine vs Engine", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="▶  Start", command=self._start,
                  bg=ACCENT, fg=BG, font=FONT_BOLD, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="⏸  Pause", command=self._toggle_pause,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="⏹  Stop", command=self._stop,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")
        self.eval_bar = EvalBar(board_col, height=576)
        self.eval_bar.pack(side="left", fill="y", padx=(0,4))
        board_frame = tk.Frame(board_col, bg=BG)
        board_frame.pack(side="left")
        self._status_var = tk.StringVar(value="Configure engines below and press Start")
        tk.Label(board_frame, textvariable=self._status_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_frame)
        self.board_widget.pack()

        right = tk.Frame(main, bg=BG2, width=280)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Engine config — explicit independent variables (no loop, avoids Tkinter readonly bug)
        f1 = tk.LabelFrame(right, text="Engine 1  (White)", bg=BG2, fg=ACCENT,
                           font=FONT_SMALL, bd=1, relief="groove")
        f1.pack(fill="x", padx=8, pady=(8,0))
        self._skill_white = tk.StringVar(value="Club (10)")
        self._cb_white = ttk.Combobox(f1, textvariable=self._skill_white,
                          values=list(self.SKILL_PRESETS.keys()),
                          state="readonly", width=22)
        self._cb_white.pack(padx=8, pady=6, anchor="w")
        self._cb_white.current(2)          # Club (10) is index 2

        f2 = tk.LabelFrame(right, text="Engine 2  (Black)", bg=BG2, fg=ACCENT,
                           font=FONT_SMALL, bd=1, relief="groove")
        f2.pack(fill="x", padx=8, pady=(4,0))
        self._skill_black = tk.StringVar(value="Advanced (16)")
        self._cb_black = ttk.Combobox(f2, textvariable=self._skill_black,
                          values=list(self.SKILL_PRESETS.keys()),
                          state="readonly", width=22)
        self._cb_black.pack(padx=8, pady=6, anchor="w")
        self._cb_black.current(3)          # Advanced (16) is index 3

        # Speed
        speed_f = tk.LabelFrame(right, text="Move delay",
                                 bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                 bd=1, relief="groove")
        speed_f.pack(fill="x", padx=8, pady=8)
        self._delay_var = tk.IntVar(value=600)
        tk.Scale(speed_f, from_=100, to=2000, orient="horizontal",
                 variable=self._delay_var, resolution=100,
                 bg=BG2, fg=FG, highlightthickness=0,
                 troughcolor=BG3, label="ms between moves",
                 length=200).pack(padx=8, pady=4)

        # Score tracker
        score_f = tk.LabelFrame(right, text="Score",
                                 bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                 bd=1, relief="groove")
        score_f.pack(fill="x", padx=8, pady=(0,8))
        self._score_var = tk.StringVar(value="W: 0   D: 0   B: 0")
        tk.Label(score_f, textvariable=self._score_var, bg=BG2,
                 fg=FG, font=FONT_BOLD).pack(pady=6)
        self._w_wins = self._draws = self._b_wins = 0

        # Move list
        tk.Label(right, text="Moves:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8)
        self._move_text = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG, font=FONT_MONO,
            height=8, wrap="word", relief="flat", state="disabled")
        self._move_text.pack(fill="both", expand=True, padx=8, pady=4)

    def _start(self):
        self._board   = chess.Board()
        self._running = True
        self._paused  = False
        self.board_widget.set_board(self._board)
        self._update_moves()
        self.eval_bar.set_score(0)
        self._schedule_next()

    def _stop(self):
        self._running = False
        if self._after_id:
            try: self.after_cancel(self._after_id)
            except: pass
        self._status_var.set("Stopped.")

    def _toggle_pause(self):
        self._paused = not self._paused
        if not self._paused and self._running:
            self._schedule_next()

    def _schedule_next(self):
        if not self._running or self._paused:
            return
        ms = self._delay_var.get()
        self._after_id = self.after(ms, self._make_move)

    def _make_move(self):
        if not self._running or self._paused:
            return
        if self._board.is_game_over():
            self._handle_game_over()
            return
        side  = "white" if self._board.turn == chess.WHITE else "black"
        skill = self.SKILL_PRESETS.get(getattr(self, f"_skill_{side}").get(), 10)
        threading.Thread(target=self._engine_move,
                         args=(skill,), daemon=True).start()

    def _engine_move(self, skill: int):
        try:
            from engine import StockfishEngine
            path = CFG.get("stockfish_path","").strip() or "stockfish"
            b    = self._board.copy()
            eng  = StockfishEngine(path=path)
            eng.open()
            try:
                eng._engine.configure({"Skill Level": skill})
            except: pass
            move  = eng.best_move(b, time_limit=0.5)
            evals = eng.analyse(b, depth=12)
            eng.close()
            self._queue.put(("move", move, evals[0].score_float))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _handle_game_over(self):
        r = self._board.result()
        if   r == "1-0": self._w_wins += 1
        elif r == "0-1": self._b_wins += 1
        else:            self._draws  += 1
        self._score_var.set(f"W: {self._w_wins}   D: {self._draws}   B: {self._b_wins}")
        self._status_var.set(f"Game over: {r}  — Press Start for another game")
        self._running = False

    def _update_moves(self):
        tmp = chess.Board()
        tokens = []
        for i, mv in enumerate(self._board.move_stack):
            if i % 2 == 0:
                tokens.append(f"{i//2+1}.")
            tokens.append(tmp.san(mv))
            tmp.push(mv)
        self._move_text.config(state="normal")
        self._move_text.delete("1.0","end")
        self._move_text.insert("end", " ".join(tokens))
        self._move_text.config(state="disabled")
        self._move_text.see("end")

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "move":
                    _, move, score = msg
                    b = self._board
                    if move and move in b.legal_moves:
                        is_cap = b.is_capture(move)
                        b.push(move)
                        self.board_widget.set_board(b, move, animate=True)
                        self.eval_bar.set_score(score)
                        side = "White" if b.turn == chess.BLACK else "Black"
                        try:
                            last_san = b.san(b.peek()) if b.move_stack else ""
                        except Exception:
                            last_san = ""
                        self._status_var.set(f"{side} played {last_san}")
                        self._update_moves()
                        if is_cap: sound_capture()
                        else:      sound_move()
                    if self._board.is_game_over():
                        self._handle_game_over()
                    else:
                        self._schedule_next()
                elif msg[0] == "error":
                    self._status_var.set(f"Engine error — check ⚙ Settings")
        except queue.Empty:
            pass
        _safe_after(self, 100, self._poll)


# ══════════════════════════════════════════════════════════════════════
# ANNOTATION TOOL TAB
# ══════════════════════════════════════════════════════════════════════

class AnnotationTab(ttk.Frame):
    """Add text comments and arrows to any game, export as annotated PGN."""

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._pgn_game   = None
        self._node       = None
        self._comments:  dict = {}     # node_id -> comment string
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="✍  Game Annotator", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Load PGN", command=self._load,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Export Annotated PGN", command=self._export,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="New blank game", command=self._new,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")

        self._title_var = tk.StringVar(value="Load or start a new game")
        tk.Label(board_col, textvariable=self._title_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_col)
        self.board_widget.pack()

        nav = tk.Frame(board_col, bg=BG)
        nav.pack(fill="x", pady=4)
        for sym, cmd in [("⟨⟨",self._go_start),("⟨",self._go_back),
                          ("⟩",self._go_fwd),("⟩⟩",self._go_end)]:
            tk.Button(nav, text=sym, command=cmd, bg=BG3, fg=FG,
                      font=FONT_BOLD, relief="flat", padx=12,
                      cursor="hand2").pack(side="left", padx=2)

        right = tk.Frame(main, bg=BG2, width=300)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Comment editor
        comment_frame = tk.LabelFrame(right, text="Comment on this position",
                                      bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                      bd=1, relief="groove")
        comment_frame.pack(fill="x", padx=8, pady=8)
        self._comment_text = tk.Text(comment_frame, bg=BG3, fg=FG,
                                     font=("Segoe UI", 10),
                                     height=5, relief="flat",
                                     insertbackground=FG, wrap="word")
        self._comment_text.pack(fill="x", padx=6, pady=6)
        tk.Button(comment_frame, text="Save comment",
                  command=self._save_comment,
                  bg=GREEN, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(pady=(0,6))

        # Hint
        tk.Label(right,
                 text="Tip: Right-click drag on the board to draw arrows.\n"
                      "Shift+click to highlight squares.\n"
                      "Press Esc to clear all overlays.",
                 bg=BG2, fg=MUTED, font=("Segoe UI",9,"italic"),
                 justify="left", wraplength=260).pack(padx=10, pady=8, anchor="w")

        # Move list
        tk.Label(right, text="Moves:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8)
        self._move_text = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG, font=FONT_MONO,
            height=10, wrap="word", relief="flat", state="disabled")
        self._move_text.pack(fill="both", expand=True, padx=8, pady=4)

    def _load(self):
        path = filedialog.askopenfilename(
            filetypes=[("PGN","*.pgn"),("All","*.*")])
        if not path: return
        try:
            import chess.pgn, io
            text = open(path).read()
            self._pgn_game = chess.pgn.read_game(io.StringIO(text))
            self._node     = self._pgn_game
            self._comments = {}
            w = self._pgn_game.headers.get("White","?")
            b = self._pgn_game.headers.get("Black","?")
            self._title_var.set(f"Annotating: {w} vs {b}")
            self._update_display()
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _new(self):
        import chess.pgn
        self._pgn_game = chess.pgn.Game()
        self._node     = self._pgn_game
        self._comments = {}
        self._title_var.set("New blank game — make moves on the board")
        # Allow board moves
        self.board_widget.on_move = self._record_move
        self.board_widget.set_board(chess.Board())

    def _record_move(self, move: chess.Move):
        if self._pgn_game and self._node is not None:
            self._node = self._node.add_variation(move)
            self._update_display()

    def _save_comment(self):
        if self._node is None: return
        node_id = id(self._node)
        comment = self._comment_text.get("1.0","end").strip()
        self._comments[node_id] = comment
        self._node.comment = comment

    def _go_start(self):
        if self._pgn_game: self._node = self._pgn_game; self._update_display()
    def _go_end(self):
        if self._pgn_game:
            n = self._pgn_game
            while n.variations: n = n.variations[0]
            self._node = n; self._update_display()
    def _go_back(self):
        if self._node and self._node.parent:
            self._node = self._node.parent; self._update_display()
    def _go_fwd(self):
        if self._node and self._node.variations:
            self._node = self._node.variations[0]; self._update_display()

    def _update_display(self):
        if not self._pgn_game: return
        b   = self._pgn_game.board()
        lm  = None
        node = self._pgn_game
        while node != self._node and node.variations:
            node = node.variations[0]
            lm   = node.move
            b.push(node.move)
        self.board_widget.set_board(b, lm)
        # Load existing comment
        self._comment_text.delete("1.0","end")
        if self._node and self._node.comment:
            self._comment_text.insert("end", self._node.comment)
        # Update move list
        tmp = self._pgn_game.board()
        tokens = []
        for i, mv in enumerate(self._pgn_game.mainline_moves()):
            if i % 2 == 0:
                tokens.append(f"{i//2+1}.")
            tokens.append(tmp.san(mv))
            tmp.push(mv)
        self._move_text.config(state="normal")
        self._move_text.delete("1.0","end")
        self._move_text.insert("end", " ".join(tokens))
        self._move_text.config(state="disabled")

    def _export(self):
        if not self._pgn_game:
            messagebox.showinfo("No game", "Load or create a game first.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".pgn",
            filetypes=[("PGN","*.pgn"),("All","*.*")],
            initialfile="annotated_game.pgn")
        if not path: return
        with open(path, "w") as f:
            exporter = chess.pgn.FileExporter(f)
            self._pgn_game.accept(exporter)
        messagebox.showinfo("Saved", f"Annotated PGN saved to {Path(path).name}")


# ══════════════════════════════════════════════════════════════════════
# MY PUZZLES TAB — custom puzzles from your own blunder positions
# ══════════════════════════════════════════════════════════════════════

class MyPuzzlesTab(ttk.Frame):
    """
    Generates puzzles from your own recorded blunder/mistake positions.
    Shows the position before the blunder and asks you to find the best move.
    Unlike SpacedRepTab (which is SRS-scheduled), this is free-form drill.
    """

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        from features import MistakeDB
        self._db      = MistakeDB()
        self._pool    = []
        self._current = None
        self._board   = chess.Board()
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="🧩  My Puzzles", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Next Puzzle", command=self._next,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Refresh", command=self._refresh,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        # Board
        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")

        self._prompt_var = tk.StringVar(value="Press Next Puzzle to begin")
        tk.Label(board_col, textvariable=self._prompt_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD,
                 wraplength=576).pack(anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_col, on_move=self._player_moved)
        self.board_widget.pack()
        self._result_var = tk.StringVar(value="")
        self._result_lbl = tk.Label(board_col, textvariable=self._result_var,
                                    bg=BG, fg=FG,
                                    font=("Segoe UI",11,"italic"),
                                    wraplength=576)
        self._result_lbl.pack(anchor="w", padx=4, pady=4)

        # Right panel
        right = tk.Frame(main, bg=BG2, width=280)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Stats
        stat_frame = tk.LabelFrame(right, text="Your Puzzle Bank",
                                   bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                   bd=1, relief="groove")
        stat_frame.pack(fill="x", padx=8, pady=8)
        self._count_var = tk.StringVar(value="—")
        tk.Label(stat_frame, text="Positions saved:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(side="left", padx=8, pady=6)
        tk.Label(stat_frame, textvariable=self._count_var,
                 bg=BG2, fg=ACCENT, font=FONT_BOLD).pack(side="left")

        # Filter
        flt = tk.LabelFrame(right, text="Filter by quality",
                             bg=BG2, fg=ACCENT, font=FONT_SMALL,
                             bd=1, relief="groove")
        flt.pack(fill="x", padx=8, pady=(0,8))
        self._quality_var = tk.StringVar(value="blunder")
        for q, lbl in [("blunder","Blunders only"),
                        ("mistake","Mistakes + Blunders"),
                        ("both","All errors")]:
            tk.Radiobutton(flt, text=lbl, variable=self._quality_var,
                           value=q, bg=BG2, fg=FG, selectcolor=BG3,
                           font=FONT_SMALL).pack(anchor="w", padx=8, pady=2)

        # Context
        ctx_frame = tk.LabelFrame(right, text="Position info",
                                  bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                  bd=1, relief="groove")
        ctx_frame.pack(fill="x", padx=8, pady=(0,8))
        self._ctx_var = tk.StringVar(value="")
        tk.Label(ctx_frame, textvariable=self._ctx_var,
                 bg=BG2, fg=FG2, font=FONT_SMALL,
                 wraplength=240, justify="left").pack(padx=8, pady=6)

        # How it works
        tk.Label(right,
                 text="Every blunder you make in a game is saved here.\n\n"
                      "Unlike the Repetition tab (which is scheduled), "
                      "this lets you drill your mistakes freely at any time.\n\n"
                      "Press B to toggle blindfold mode on any tab.",
                 bg=BG2, fg=MUTED, font=("Segoe UI",9,"italic"),
                 wraplength=240, justify="left").pack(padx=8, pady=4, anchor="w")

        # Score
        self._score_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self._score_var,
                 bg=BG2, fg=FG, font=FONT_BOLD).pack(padx=8, pady=4)
        self._correct = self._total = 0

        self._refresh()

    def _refresh(self):
        from features import MistakeDB
        self._db = MistakeDB()
        self._count_var.set(str(self._db.total()))

    def _build_pool(self):
        q = self._quality_var.get()
        if q == "blunder":
            self._pool = [i for i,m in enumerate(self._db.items)
                          if m.get("quality","") == "blunder"]
        elif q == "mistake":
            self._pool = [i for i,m in enumerate(self._db.items)
                          if m.get("quality","") in ("blunder","mistake")]
        else:
            self._pool = list(range(len(self._db.items)))
        random.shuffle(self._pool)

    def _next(self):
        self._refresh()
        if not self._db.items:
            self._prompt_var.set(
                "No mistakes saved yet.\n\n"
                "Play some games in the Play or Coach tab — "
                "your blunders are automatically recorded here.")
            return
        if not self._pool:
            self._build_pool()
        if not self._pool:
            self._prompt_var.set("No positions match that filter.")
            return
        idx = self._pool.pop(0)
        self._current = self._db.items[idx]
        try:
            self._board = chess.Board(self._current["fen"])
        except Exception:
            self._next(); return
        side = "White" if self._board.turn == chess.WHITE else "Black"
        self.board_widget.flipped = (self._board.turn == chess.BLACK)
        self.board_widget.set_board(self._board)
        self._prompt_var.set(f"{side} to move — find the best move")
        self._result_var.set("")
        ctx = []
        if self._current.get("opening"):
            ctx.append(f"Opening: {self._current['opening']}")
        ctx.append(f"Quality: {self._current.get('quality','?')}")
        ctx.append(f"You played: {self._current.get('move','?')}")
        ctx.append(f"Added: {self._current.get('added','?')}")
        self._ctx_var.set("\n".join(ctx))

    def _player_moved(self, move: chess.Move):
        if not self._current:
            return
        best = self._current.get("best","")
        if not best:
            self._result_var.set("No reference move stored for this position.")
            return
        try:
            best_move = chess.Move.from_uci(best)
        except Exception:
            return
        self._total += 1
        if move == best_move:
            self._correct += 1
            sound_move()
            self._result_var.set("✓  Correct! That is the best move.")
            self._result_lbl.config(fg=GREEN)
        else:
            sound_capture()
            best_san = (self._board.san(best_move)
                        if best_move in self._board.legal_moves else best)
            self._result_var.set(f"✗  The best move was {best_san}.")
            self._result_lbl.config(fg=RED)
        acc = int(100 * self._correct / self._total) if self._total else 0
        self._score_var.set(
            f"✓ {self._correct}  ✗ {self._total-self._correct}  "
            f"Accuracy: {acc}%")
        self.after(1600, self._next)




# ══════════════════════════════════════════════════════════════════════
# CHESS.COM GAME IMPORTER TAB
# ══════════════════════════════════════════════════════════════════════

class ChesscomTab(ttk.Frame):
    """Download and review your Chess.com games via their public API."""

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._games   = []
        self._current = None
        self._pgn_game = None
        self._node    = None
        self._queue   = queue.Queue()
        self._annotations = []
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="♟  Chess.com Importer", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)

        usr_frame = tk.Frame(self, bg=BG2)
        usr_frame.pack(fill="x", padx=8, pady=4)
        tk.Label(usr_frame, text="Chess.com username:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(side="left")
        self._user_var = tk.StringVar(value=CFG.get("chesscom_username",""))
        tk.Entry(usr_frame, textvariable=self._user_var, bg=BG3, fg=FG,
                 font=FONT_SMALL, relief="flat", insertbackground=FG,
                 width=20).pack(side="left", padx=6)
        tk.Label(usr_frame, text="Month:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(side="left")
        import datetime
        now = datetime.datetime.now()
        months = []
        for i in range(12):
            dt = datetime.datetime(now.year if now.month-i>0 else now.year-1,
                                   (now.month-i-1)%12+1, 1)
            months.append(dt.strftime("%Y/%m"))
        self._month_var = tk.StringVar(value=months[0])
        ttk.Combobox(usr_frame, textvariable=self._month_var,
                     values=months, width=9,
                     state="readonly").pack(side="left", padx=4)
        tk.Button(usr_frame, text="Download", command=self._download,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="left", padx=6)
        tk.Button(usr_frame, text="Analyse selected",
                  command=self._analyse,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="left", padx=4)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        list_frame = tk.Frame(main, bg=BG2, width=360)
        list_frame.pack(side="left", fill="y")
        list_frame.pack_propagate(False)
        cols = ("Date","White","Black","Result","Time Control")
        self.tree = ttk.Treeview(list_frame, columns=cols,
                                  show="headings", height=32)
        ws = {"Date":85,"White":90,"Black":90,"Result":55,"Time Control":70}
        for col in cols:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=ws[col], anchor="center")
        self.tree.pack(fill="both", expand=True, padx=4, pady=4)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        right = tk.Frame(main, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(8,0))
        board_col = tk.Frame(right, bg=BG)
        board_col.pack(side="left")
        self.board_widget = BoardWidget(board_col)
        self.board_widget.pack()
        nav = tk.Frame(board_col, bg=BG)
        nav.pack(fill="x", pady=4)
        for sym,cmd in [("⟨⟨",self._go_start),("⟨",self._go_back),
                          ("⟩",self._go_fwd),("⟩⟩",self._go_end)]:
            tk.Button(nav, text=sym, command=cmd, bg=BG3, fg=FG,
                      font=FONT_BOLD, relief="flat", padx=12,
                      cursor="hand2").pack(side="left", padx=2)

        info_col = tk.Frame(right, bg=BG2, width=260)
        info_col.pack(side="left", fill="both", expand=True, padx=(8,0))
        info_col.pack_propagate(False)
        self._title_lbl = tk.Label(info_col, text="Select a game",
                                    bg=BG2, fg=ACCENT, font=FONT_BOLD,
                                    wraplength=240, justify="left")
        self._title_lbl.pack(padx=8, pady=(12,4), anchor="w")
        self._ann_var = tk.StringVar(value="")
        tk.Label(info_col, textvariable=self._ann_var, bg=BG2, fg=YELLOW,
                 font=FONT_SMALL, wraplength=240, justify="left").pack(
            padx=8, anchor="w")
        tk.Label(info_col, text="Moves:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(8,0))
        self._move_text = scrolledtext.ScrolledText(
            info_col, bg=BG3, fg=FG, font=FONT_MONO,
            height=14, wrap="word", relief="flat", state="disabled")
        self._move_text.pack(fill="both", expand=True, padx=8, pady=4)
        self._status_var = tk.StringVar(
            value="Enter your Chess.com username and press Download")
        tk.Label(self, textvariable=self._status_var, bg=BG, fg=MUTED,
                 font=FONT_SMALL).pack(pady=4)

    def _download(self):
        username = self._user_var.get().strip()
        if not username:
            messagebox.showwarning("No username",
                                   "Enter your Chess.com username first.")
            return
        CFG["chesscom_username"] = username
        save_config(CFG)
        month = self._month_var.get()          # e.g. "2024/03"
        self._status_var.set(f"Downloading {month} games for {username}…")
        self.tree.delete(*self.tree.get_children())
        threading.Thread(target=self._fetch,
                         args=(username, month), daemon=True).start()

    def _fetch(self, username: str, month: str):
        try:
            import urllib.request
            url = (f"https://api.chess.com/pub/player/{username}"
                   f"/games/{month}")
            req = urllib.request.Request(
                url, headers={"User-Agent":"ChessTrainingSystem/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                import json
                data = json.loads(resp.read().decode())
            games = data.get("games", [])
            self._queue.put(("games", games))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "games":
                    self._games = msg[1]
                    self._populate()
                elif msg[0] == "analysis_done":
                    _, anns = msg
                    self._annotations = anns
                    self._show_analysis()
                elif msg[0] == "error":
                    self._status_var.set(f"Error: {msg[1]}")
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _populate(self):
        self.tree.delete(*self.tree.get_children())
        self._filtered = self._games
        for g in self._games:
            white  = g.get("white",{}).get("username","?")
            black  = g.get("black",{}).get("username","?")
            wres   = g.get("white",{}).get("result","?")
            result = ("1-0" if wres=="win" else
                      "0-1" if wres in ("checkmated","timeout","resigned",
                                         "abandoned") else "½-½")
            tc     = g.get("time_class","?")
            ts     = g.get("end_time",0)
            import datetime
            try:
                date = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            except Exception:
                date = "?"
            self.tree.insert("","end",
                              values=(date,white,black,result,tc))
        self._status_var.set(
            f"Downloaded {len(self._games)} games for {self._month_var.get()}.")

    def _on_select(self, _):
        sel = self.tree.selection()
        if not sel: return
        idx = self.tree.index(sel[0])
        if idx >= len(self._games): return
        self._current = self._games[idx]
        pgn_text = self._current.get("pgn","")
        if not pgn_text: return
        import chess.pgn, io
        self._pgn_game = chess.pgn.read_game(io.StringIO(pgn_text))
        self._node     = self._pgn_game
        self._annotations = []
        w = self._current.get("white",{}).get("username","?")
        b = self._current.get("black",{}).get("username","?")
        self._title_lbl.config(text=f"{w}  vs  {b}")
        self._ann_var.set("")
        self._update_board()
        self._update_moves()

    def _update_board(self):
        if not self._pgn_game: return
        b = self._pgn_game.board(); lm = None
        node = self._pgn_game
        while node != self._node and node.variations:
            node = node.variations[0]; lm = node.move; b.push(node.move)
        self.board_widget.set_board(b, lm)

    def _update_moves(self):
        if not self._pgn_game: return
        tmp = self._pgn_game.board(); tokens = []
        for i, mv in enumerate(self._pgn_game.mainline_moves()):
            if i%2==0: tokens.append(f"{i//2+1}.")
            tokens.append(tmp.san(mv)); tmp.push(mv)
        self._move_text.config(state="normal")
        self._move_text.delete("1.0","end")
        self._move_text.insert("end"," ".join(tokens))
        self._move_text.config(state="disabled")

    def _go_start(self):
        if self._pgn_game: self._node=self._pgn_game; self._update_board()
    def _go_end(self):
        if self._pgn_game:
            n=self._pgn_game
            while n.variations: n=n.variations[0]
            self._node=n; self._update_board()
    def _go_back(self):
        if self._node and self._node.parent:
            self._node=self._node.parent; self._update_board()
    def _go_fwd(self):
        if self._node and self._node.variations:
            self._node=self._node.variations[0]; self._update_board()

    def _analyse(self):
        sel = self.tree.selection()
        if not sel: messagebox.showinfo("Select","Select a game first."); return
        idx = self.tree.index(sel[0])
        pgn_text = self._games[idx].get("pgn","")
        if not pgn_text: return
        self._status_var.set("Analysing… this may take a moment.")
        threading.Thread(target=self._run_analysis,
                         args=(pgn_text,), daemon=True).start()

    def _run_analysis(self, pgn_text):
        try:
            import chess.pgn, io
            from engine import StockfishEngine
            from classifier import annotate_game
            game = chess.pgn.read_game(io.StringIO(pgn_text))
            path = CFG.get("stockfish_path","").strip() or "stockfish"
            with StockfishEngine(path=path) as eng:
                anns = annotate_game(game, eng, depth=16)
            self._queue.put(("analysis_done", anns))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _show_analysis(self):
        if not self._annotations: return
        from classifier import MoveQuality
        import math
        blunders = sum(1 for a in self._annotations
                       if a.quality==MoveQuality.BLUNDER)
        mistakes = sum(1 for a in self._annotations
                       if a.quality==MoveQuality.MISTAKE)
        cpls = [a.centipawn_loss for a in self._annotations]
        avg_cpl = sum(cpls)/len(cpls) if cpls else 0
        accuracy = max(0, 103.1668*math.exp(-0.04354*avg_cpl)-3.1669)
        self._ann_var.set(
            f"Accuracy: {accuracy:.1f}%   Avg CPL: {avg_cpl:.1f}   "
            f"Blunders: {blunders}   Mistakes: {mistakes}")
        self._status_var.set("Analysis complete.")


# ══════════════════════════════════════════════════════════════════════
# LICHESS PUZZLE DATABASE TAB
# ══════════════════════════════════════════════════════════════════════

class PuzzleDbTab(ttk.Frame):
    """
    Download and drill real rated puzzles from the Lichess puzzle database.
    Uses the Lichess API to fetch puzzles by rating range and theme.
    Downloaded puzzles are cached to lichess_puzzles.json.
    """

    PUZZLE_CACHE = Path(__file__).parent / "lichess_puzzles.json"
    THEMES = ["any","mateIn1","mateIn2","fork","pin","skewer","discoveredAttack",
              "backRankMate","hangingPiece","endgame","opening","middlegame",
              "sacrifice","deflection","clearance","interference"]

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._puzzles: list = []
        self._idx          = 0
        self._board        = chess.Board()
        self._current      = None
        self._move_idx     = 0
        self._solved       = False
        self._correct      = 0
        self._total        = 0
        self._streak       = 0
        self._queue        = queue.Queue()
        self._load_cache()
        self._build()
        _safe_after(self, 200, self._poll)

    def _load_cache(self):
        if self.PUZZLE_CACHE.exists():
            try:
                self._puzzles = json.loads(
                    self.PUZZLE_CACHE.read_text()).get("puzzles",[])
            except Exception:
                self._puzzles = []

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="♞  Lichess Puzzles", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Next Puzzle", command=self._next,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Hint", command=self._hint,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Download 50 Puzzles",
                  command=self._download,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")
        self._info_var = tk.StringVar(value="Download puzzles or press Next Puzzle")
        tk.Label(board_col, textvariable=self._info_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_col, on_move=self._player_moved)
        self.board_widget.pack()
        self._result_var = tk.StringVar(value="")
        self._result_lbl = tk.Label(board_col, textvariable=self._result_var,
                                    bg=BG, fg=FG,
                                    font=("Segoe UI",11,"italic"),
                                    wraplength=576)
        self._result_lbl.pack(anchor="w", padx=4, pady=4)

        right = tk.Frame(main, bg=BG2, width=280)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Download controls
        dl = tk.LabelFrame(right, text="Download options",
                           bg=BG2, fg=ACCENT, font=FONT_SMALL,
                           bd=1, relief="groove")
        dl.pack(fill="x", padx=8, pady=8)
        tk.Label(dl, text="Min rating:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=0,column=0,padx=6,pady=4,sticky="w")
        self._min_rating = tk.IntVar(value=1000)
        tk.Scale(dl, from_=600, to=2400, orient="horizontal",
                 variable=self._min_rating, resolution=100,
                 bg=BG2, fg=FG, highlightthickness=0,
                 troughcolor=BG3, length=140).grid(row=0,column=1,padx=4)
        tk.Label(dl, text="Theme:", bg=BG2, fg=FG,
                 font=FONT_SMALL).grid(row=1,column=0,padx=6,sticky="w")
        self._theme_var = tk.StringVar(value="any")
        ttk.Combobox(dl, textvariable=self._theme_var,
                     values=self.THEMES, width=18,
                     state="readonly").grid(row=1,column=1,padx=4,pady=4)

        # Score
        score_frame = tk.Frame(right, bg=BG3)
        score_frame.pack(fill="x", padx=8, pady=(0,8))
        self._score_var = tk.StringVar(value="✓ 0   ✗ 0   Streak: 0")
        tk.Label(score_frame, textvariable=self._score_var,
                 bg=BG3, fg=FG, font=FONT_BOLD).pack(pady=8)

        # Cache status
        self._cache_var = tk.StringVar(
            value=f"{len(self._puzzles)} puzzles in cache")
        tk.Label(right, textvariable=self._cache_var,
                 bg=BG2, fg=MUTED, font=FONT_SMALL).pack(padx=8, pady=4)

        # Puzzle info
        info_frame = tk.LabelFrame(right, text="Puzzle info",
                                   bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                   bd=1, relief="groove")
        info_frame.pack(fill="x", padx=8, pady=(0,8))
        self._puzzle_info = tk.Label(info_frame, text="",
                                      bg=BG2, fg=FG2, font=FONT_SMALL,
                                      wraplength=240, justify="left")
        self._puzzle_info.pack(padx=8, pady=6)

        self._status_var = tk.StringVar(value="")
        tk.Label(self, textvariable=self._status_var,
                 bg=BG, fg=MUTED, font=FONT_SMALL).pack(pady=2)

    def _download(self):
        rating = self._min_rating.get()
        theme  = self._theme_var.get()
        max_r  = rating + 200
        self._status_var.set(f"Downloading puzzles ({rating}–{max_r})…")
        threading.Thread(target=self._fetch_puzzles,
                         args=(rating, max_r, theme), daemon=True).start()

    def _fetch_puzzles(self, min_r: int, max_r: int, theme: str):
        try:
            import urllib.request
            # Lichess puzzle API
            theme_param = f"&themes={theme}" if theme != "any" else ""
            url = (f"https://lichess.org/api/puzzle/batch"
                   f"?nb=50&difficulty={min_r}{theme_param}")
            req = urllib.request.Request(
                url, headers={"Accept":"application/json",
                              "User-Agent":"ChessTrainingSystem/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode())
            puzzles = data.get("puzzles", [])
            self._queue.put(("puzzles", puzzles))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "puzzles":
                    new = msg[1]
                    self._puzzles.extend(new)
                    # Save cache
                    self.PUZZLE_CACHE.write_text(
                        json.dumps({"puzzles": self._puzzles[-500:]},
                                   indent=2))
                    self._puzzles = self._puzzles[-500:]
                    self._cache_var.set(
                        f"{len(self._puzzles)} puzzles in cache")
                    self._status_var.set(
                        f"Downloaded {len(new)} puzzles.")
                    random.shuffle(self._puzzles)
                    self._idx = 0
                elif msg[0] == "error":
                    self._status_var.set(f"Error: {msg[1]}")
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _next(self):
        if not self._puzzles:
            self._info_var.set(
                "No puzzles downloaded yet. Press 'Download 50 Puzzles' above.")
            return
        if self._idx >= len(self._puzzles):
            self._idx = 0
            random.shuffle(self._puzzles)
        self._current  = self._puzzles[self._idx]
        self._idx     += 1
        self._move_idx = 0
        self._solved   = False

        # Lichess puzzle format: game.pgn + puzzle.initialPly + moves
        puzzle = self._current.get("puzzle",{})
        game   = self._current.get("game",{})
        pgn    = game.get("pgn","")
        ply    = puzzle.get("initialPly",0)
        self._solution = puzzle.get("solution",[])   # UCI list

        # Build board up to initialPly
        import chess.pgn, io as _io
        g = chess.pgn.read_game(_io.StringIO(pgn))
        b = g.board() if g else chess.Board()
        if g:
            for i,mv in enumerate(g.mainline_moves()):
                if i >= ply: break
                b.push(mv)
        self._board = b
        self.board_widget.flipped = (b.turn == chess.BLACK)
        self.board_widget.set_board(b)

        side  = "White" if b.turn==chess.WHITE else "Black"
        rating = puzzle.get("rating",0)
        themes = ", ".join(puzzle.get("themes",[])[:3])
        self._info_var.set(f"{side} to move  —  Rating: {rating}")
        self._puzzle_info.config(text=f"Themes: {themes}\n"
                                       f"Puzzle ID: {puzzle.get('id','?')}")
        self._result_var.set("")

    def _hint(self):
        if not self._current or not self._solution: return
        if self._move_idx < len(self._solution):
            b = self._board.copy()
            mv = chess.Move.from_uci(self._solution[self._move_idx])
            hint_san = b.san(mv) if mv in b.legal_moves else self._solution[self._move_idx]
            self._result_var.set(f"💡  Hint: {hint_san[:2]}…")
            self._result_lbl.config(fg=YELLOW)

    def _player_moved(self, move: chess.Move):
        if not self._current or self._solved: return
        if self._move_idx >= len(self._solution): return

        expected = chess.Move.from_uci(self._solution[self._move_idx])
        if move == expected:
            self._board.push(move)
            self._move_idx += 1
            sound_move()
            # Auto-play opponent response if there is one
            if self._move_idx < len(self._solution):
                opp = chess.Move.from_uci(self._solution[self._move_idx])
                if opp in self._board.legal_moves:
                    self._board.push(opp)
                    self._move_idx += 1
                    self.board_widget.set_board(self._board, opp)
            else:
                self.board_widget.set_board(self._board, move)

            if self._move_idx >= len(self._solution):
                self._solved  = True
                self._correct += 1
                self._total   += 1
                self._streak  += 1
                self._result_var.set("✓  Solved!")
                self._result_lbl.config(fg=GREEN)
                self._update_score()
            else:
                self._result_var.set("✓  Correct, keep going…")
                self._result_lbl.config(fg=GREEN)
        else:
            self._total  += 1
            self._streak  = 0
            best_san = (self._board.san(expected)
                        if expected in self._board.legal_moves
                        else self._solution[self._move_idx])
            self._result_var.set(
                f"✗  Incorrect. The move was {best_san}. Press Next to continue.")
            self._result_lbl.config(fg=RED)
            self._solved = True
            self._update_score()
            sound_capture()

    def _update_score(self):
        acc = int(100*self._correct/self._total) if self._total else 0
        self._score_var.set(
            f"✓ {self._correct}   ✗ {self._total-self._correct}   "
            f"Streak: {self._streak}   Acc: {acc}%")


# ══════════════════════════════════════════════════════════════════════
# OPENING EXPLORER TAB
# ══════════════════════════════════════════════════════════════════════

class OpeningExplorerTab(ttk.Frame):
    """
    Shows Lichess opening explorer stats (games, W/D/L %, top moves)
    for the current board position using the Lichess Explorer API.
    """

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._board  = chess.Board()
        self._queue  = queue.Queue()
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="📊  Opening Explorer", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Explore position", command=self._explore,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Reset board", command=self._reset,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")
        self._opening_var = tk.StringVar(value="Starting position")
        tk.Label(board_col, textvariable=self._opening_var,
                 bg=BG, fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_col, on_move=self._on_move)
        self.board_widget.pack()

        right = tk.Frame(main, bg=BG2, width=380)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Database selector
        db_frame = tk.Frame(right, bg=BG2)
        db_frame.pack(fill="x", padx=8, pady=(8,4))
        tk.Label(db_frame, text="Database:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(side="left")
        self._db_var = tk.StringVar(value="lichess")
        for val, lbl in [("lichess","Lichess Masters"),
                          ("masters","All Masters"),
                          ("player","My games")]:
            tk.Radiobutton(db_frame, text=lbl, variable=self._db_var,
                           value=val, bg=BG2, fg=FG, selectcolor=BG3,
                           font=FONT_SMALL).pack(side="left", padx=6)

        # Global stats bar
        self._stats_canvas = tk.Canvas(right, height=28, bg=BG2,
                                        highlightthickness=0)
        self._stats_canvas.pack(fill="x", padx=8, pady=(4,0))
        self._stats_canvas.bind("<Configure>", lambda e: self._draw_stats_bar())
        self._stats_data = None

        # Total games label
        self._total_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self._total_var, bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(2,4))

        # Move table
        tk.Label(right, text="Top moves:", bg=BG2, fg=ACCENT,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(4,0))
        cols = ("Move","Games","White%","Draw%","Black%")
        self.moves_tree = ttk.Treeview(right, columns=cols,
                                        show="headings", height=12)
        ws = {"Move":60,"Games":80,"White%":65,"Draw%":65,"Black%":65}
        for col in cols:
            self.moves_tree.heading(col, text=col)
            self.moves_tree.column(col, width=ws[col], anchor="center")
        self.moves_tree.pack(fill="x", padx=8, pady=4)
        self.moves_tree.bind("<<TreeviewSelect>>", self._on_move_select)

        # Opening name / notes panel
        tk.Label(right, text="Opening:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(4,0))
        self._opening_text = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG2, font=("Segoe UI",9,"italic"),
            height=4, wrap="word", relief="flat", state="disabled")
        self._opening_text.pack(fill="x", padx=8, pady=4)

        self._status_var = tk.StringVar(value="Make moves on the board or press Explore")
        tk.Label(self, textvariable=self._status_var, bg=BG, fg=MUTED,
                 font=FONT_SMALL).pack(pady=4)

    def _on_move(self, move: chess.Move):
        self._explore()

    def _reset(self):
        self._board = chess.Board()
        self.board_widget.set_board(self._board)
        self._opening_var.set("Starting position")
        self.moves_tree.delete(*self.moves_tree.get_children())
        self._stats_data = None
        self._draw_stats_bar()

    def _explore(self):
        fen = self._board.fen()
        db  = self._db_var.get()
        self._status_var.set("Fetching from Lichess Explorer…")
        threading.Thread(target=self._fetch, args=(fen, db),
                         daemon=True).start()

    def _fetch(self, fen: str, db: str):
        try:
            import urllib.request, urllib.parse
            base = "https://explorer.lichess.ovh/lichess" if db=="lichess" else \
                   "https://explorer.lichess.ovh/masters"
            params = urllib.parse.urlencode({"fen": fen, "moves": 10,
                                              "topGames": 0, "recentGames": 0})
            url = f"{base}?{params}"
            req = urllib.request.Request(
                url, headers={"User-Agent":"ChessTrainingSystem/1.0"})
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode())
            self._queue.put(("explorer", data))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "explorer":
                    self._populate(msg[1])
                elif msg[0] == "error":
                    self._status_var.set(f"Explorer error: {msg[1]}")
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _populate(self, data: dict):
        total = (data.get("white",0) + data.get("draws",0)
                 + data.get("black",0))
        if total == 0:
            self._status_var.set("No games found for this position.")
            return

        w_pct = 100*data.get("white",0)/total
        d_pct = 100*data.get("draws",0)/total
        b_pct = 100*data.get("black",0)/total
        self._stats_data = (w_pct, d_pct, b_pct)
        self._draw_stats_bar()
        self._total_var.set(
            f"{total:,} games  —  White {w_pct:.0f}%  /  "
            f"Draw {d_pct:.0f}%  /  Black {b_pct:.0f}%")

        # Opening name
        opening = data.get("opening",{})
        op_name = opening.get("name","") if opening else ""
        self._opening_var.set(op_name or get_opening_name(self._board))
        self._opening_text.config(state="normal")
        self._opening_text.delete("1.0","end")
        if op_name:
            self._opening_text.insert("end", op_name)
        self._opening_text.config(state="disabled")

        # Moves table
        self.moves_tree.delete(*self.moves_tree.get_children())
        for mv in data.get("moves",[]):
            san   = mv.get("san","?")
            games = mv.get("white",0)+mv.get("draws",0)+mv.get("black",0)
            if games == 0: continue
            wp = f"{100*mv['white']/games:.0f}%"
            dp = f"{100*mv['draws']/games:.0f}%"
            bp = f"{100*mv['black']/games:.0f}%"
            self.moves_tree.insert("","end",
                values=(san, f"{games:,}", wp, dp, bp))

        self._status_var.set(f"Explorer data loaded — {total:,} games.")

    def _draw_stats_bar(self):
        self._stats_canvas.delete("all")
        w = self._stats_canvas.winfo_width() or 340
        h = 28
        if not self._stats_data:
            self._stats_canvas.create_rectangle(0,0,w,h, fill=BG3, outline="")
            self._stats_canvas.create_text(w//2, h//2, text="No data",
                                            fill=MUTED, font=FONT_SMALL)
            return
        wp, dp, bp = self._stats_data
        # White section
        w_w = int(w * wp/100)
        d_w = int(w * dp/100)
        b_w = w - w_w - d_w
        self._stats_canvas.create_rectangle(0,0,w_w,h, fill="#F0EDE8",outline="")
        self._stats_canvas.create_rectangle(w_w,0,w_w+d_w,h, fill="#888888",outline="")
        self._stats_canvas.create_rectangle(w_w+d_w,0,w,h, fill="#1A1A1A",outline="")
        for x, label, fg_col in [
            (w_w//2, f"{wp:.0f}%", "#333333"),
            (w_w+d_w//2, f"{dp:.0f}%", "#FFFFFF"),
            (w_w+d_w+b_w//2, f"{bp:.0f}%", "#CCCCCC"),
        ]:
            if x > 15:
                self._stats_canvas.create_text(x, h//2, text=label,
                    font=("Segoe UI",9), fill=fg_col)

    def _on_move_select(self, _):
        sel = self.moves_tree.selection()
        if not sel: return
        san = self.moves_tree.item(sel[0])["values"][0]
        try:
            mv = self._board.parse_san(san)
            if mv in self._board.legal_moves:
                self._board.push(mv)
                self.board_widget.set_board(self._board, mv)
                self._explore()
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════
# TABLEBASE LOOKUP TAB
# ══════════════════════════════════════════════════════════════════════

class TablebaseTab(ttk.Frame):
    """
    Queries the Lichess tablebase API for positions with ≤7 pieces.
    Shows the perfect result and best move with DTZ (distance to zeroing).
    """

    DTZ_COLOURS = {"win":GREEN, "loss":RED, "draw":YELLOW, "unknown":MUTED}
    RESULT_ICONS = {"win":"♛  White wins", "loss":"♚  Black wins",
                    "draw":"½  Draw", "unknown":"?  Unknown"}

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._board = chess.Board()
        self._queue = queue.Queue()
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="⚡  Tablebase Lookup", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Lookup", command=self._lookup,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Reset", command=self._reset,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")
        self._piece_count_var = tk.StringVar(value="Starting position (32 pieces — too many)")
        tk.Label(board_col, textvariable=self._piece_count_var,
                 bg=BG, fg=MUTED, font=("Segoe UI",9,"italic")).pack(
            anchor="w", padx=4, pady=(0,4))
        self.board_widget = BoardWidget(board_col, on_move=self._on_move)
        self.board_widget.pack()

        # FEN input
        fen_frame = tk.Frame(board_col, bg=BG)
        fen_frame.pack(fill="x", pady=4)
        self._fen_var = tk.StringVar(value="")
        tk.Entry(fen_frame, textvariable=self._fen_var, bg=BG3, fg=FG,
                 font=("Consolas",9), relief="flat",
                 insertbackground=FG).pack(side="left", fill="x",
                                            expand=True, padx=(0,4))
        tk.Button(fen_frame, text="Apply FEN", command=self._apply_fen,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=6, cursor="hand2").pack(side="left")

        right = tk.Frame(main, bg=BG2, width=300)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Result display
        result_frame = tk.LabelFrame(right, text="Perfect play result",
                                     bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                     bd=1, relief="groove")
        result_frame.pack(fill="x", padx=8, pady=8)
        self._result_var = tk.StringVar(value="—")
        self._result_lbl = tk.Label(result_frame, textvariable=self._result_var,
                                     bg=BG2, fg=FG,
                                     font=("Segoe UI",20))
        self._result_lbl.pack(pady=12)

        self._dtz_var = tk.StringVar(value="")
        tk.Label(result_frame, textvariable=self._dtz_var,
                 bg=BG2, fg=FG2, font=FONT_SMALL).pack(pady=(0,8))

        # Best moves
        tk.Label(right, text="Best moves (optimal play):", bg=BG2, fg=ACCENT,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(4,0))
        cols = ("Move","Result","DTZ","Category")
        self.move_tree = ttk.Treeview(right, columns=cols,
                                       show="headings", height=10)
        ws = {"Move":60,"Result":70,"DTZ":50,"Category":80}
        for col in cols:
            self.move_tree.heading(col,text=col)
            self.move_tree.column(col,width=ws[col],anchor="center")
        self.move_tree.pack(fill="x", padx=8, pady=4)
        self.move_tree.bind("<<TreeviewSelect>>", self._on_move_select)

        # Explanation
        tk.Label(right, text="DTZ = Distance to Zeroing (captures/pawns).\nLower is faster progress.",
                 bg=BG2, fg=MUTED, font=("Segoe UI",8,"italic"),
                 justify="left", wraplength=250).pack(padx=8, pady=4, anchor="w")

        self._status_var = tk.StringVar(value="Set up a position with ≤ 7 pieces and press Lookup")
        tk.Label(self, textvariable=self._status_var, bg=BG, fg=MUTED,
                 font=FONT_SMALL).pack(pady=4)

    def _reset(self):
        self._board = chess.Board()
        self.board_widget.set_board(self._board)
        self._update_piece_count()
        self.move_tree.delete(*self.move_tree.get_children())
        self._result_var.set("—")
        self._dtz_var.set("")

    def _on_move(self, move: chess.Move):
        self._update_piece_count()
        pc = self._piece_count()
        if pc <= 7:
            self._lookup()

    def _apply_fen(self):
        try:
            self._board = chess.Board(self._fen_var.get().strip())
            self.board_widget.set_board(self._board)
            self._update_piece_count()
        except Exception:
            self._status_var.set("Invalid FEN.")

    def _piece_count(self):
        return len(self._board.piece_map())

    def _update_piece_count(self):
        pc = self._piece_count()
        if pc <= 7:
            self._piece_count_var.set(
                f"{pc} pieces — tablebase available ✓")
        else:
            self._piece_count_var.set(
                f"{pc} pieces — need ≤ 7 for tablebase lookup")

    def _lookup(self):
        pc = self._piece_count()
        if pc > 7:
            self._status_var.set(
                f"Too many pieces ({pc}). Remove pieces until ≤ 7.")
            return
        fen = self._board.fen()
        self._status_var.set("Querying Lichess tablebase…")
        threading.Thread(target=self._fetch, args=(fen,),
                         daemon=True).start()

    def _fetch(self, fen: str):
        try:
            import urllib.request, urllib.parse
            url = ("https://tablebase.lichess.ovh/standard?"
                   + urllib.parse.urlencode({"fen": fen}))
            req = urllib.request.Request(
                url, headers={"User-Agent":"ChessTrainingSystem/1.0"})
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode())
            self._queue.put(("tablebase", data))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "tablebase":
                    self._populate(msg[1])
                elif msg[0] == "error":
                    self._status_var.set(f"Tablebase error: {msg[1]}")
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _populate(self, data: dict):
        cat   = data.get("category","unknown")
        dtz   = data.get("dtz")
        dtm   = data.get("dtm")
        col   = self.DTZ_COLOURS.get(cat, MUTED)
        label = self.RESULT_ICONS.get(cat, f"? {cat}")
        self._result_var.set(label)
        self._result_lbl.config(fg=col)
        parts = []
        if dtz is not None:
            parts.append(f"DTZ: {dtz}")
        if dtm is not None:
            parts.append(f"Mate in: {dtm//2 + dtm%2}" if dtm > 0
                         else f"Mated in: {abs(dtm)//2}")
        self._dtz_var.set("  ·  ".join(parts) if parts else "")

        self.move_tree.delete(*self.move_tree.get_children())
        cat_colours = {"win":"#2D6A2D","loss":"#6A2D2D","draw":"#5A5A00"}
        for mv in data.get("moves",[]):
            san  = mv.get("san","?")
            mcat = mv.get("category","?")
            mdtz = mv.get("dtz","?")
            mcat_disp = {"win":"Win","loss":"Loss","draw":"Draw",
                          "cursed-win":"Cursed Win",
                          "blessed-loss":"Blessed Loss"}.get(mcat, mcat)
            iid = self.move_tree.insert(
                "","end", values=(san, mcat_disp, mdtz, mcat))
            col_bg = cat_colours.get(mcat,"")
        # Colour rows
        for row in self.move_tree.get_children():
            vals = self.move_tree.item(row)["values"]
            if vals:
                mcat = vals[3] if len(vals)>3 else ""
                row_col = {"win":GREEN,"loss":RED,"draw":YELLOW}.get(mcat,FG)
                self.move_tree.tag_configure(mcat, foreground=row_col)

        self._status_var.set("Tablebase result loaded.")

    def _on_move_select(self, _):
        sel = self.move_tree.selection()
        if not sel: return
        san = self.move_tree.item(sel[0])["values"][0]
        try:
            mv = self._board.parse_san(san)
            if mv in self._board.legal_moves:
                self._board.push(mv)
                self.board_widget.set_board(self._board, mv)
                self._update_piece_count()
                self._lookup()
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════
# SPEECH-TO-MOVE TAB
# ══════════════════════════════════════════════════════════════════════

class SpeechTab(ttk.Frame):
    """
    Speak moves aloud — say 'e4', 'knight f3', 'castle kingside', etc.
    Uses SpeechRecognition + Google Speech API (free tier).
    Requires: pip install SpeechRecognition pyaudio
    """

    PIECE_WORDS = {
        "pawn":"", "knight":"n", "bishop":"b", "rook":"r",
        "queen":"q", "king":"k",
        "horse":"n", "castle":"r", "tower":"r",
    }
    SQUARE_WORDS = {
        "alpha":"a","bravo":"b","charlie":"c","delta":"d",
        "echo":"e","foxtrot":"f","golf":"g","hotel":"h",
    }

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._board    = chess.Board()
        self._listening = False
        self._sr_ok    = False
        self._build()
        self._check_deps()

    def _check_deps(self):
        try:
            import speech_recognition  # noqa
            self._sr_ok = True
            self._status_var.set("Microphone ready. Press Listen and speak your move.")
        except ImportError:
            self._status_var.set(
                "SpeechRecognition not installed.\n"
                "Run:  pip install SpeechRecognition pyaudio")

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="🎙  Speech to Move", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")
        self.board_widget = BoardWidget(board_col, on_move=self._manual_move)
        self.board_widget.pack()

        # Controls under board
        ctrl = tk.Frame(board_col, bg=BG)
        ctrl.pack(fill="x", pady=8)
        self._listen_btn = tk.Button(
            ctrl, text="🎙  Listen", command=self._toggle_listen,
            bg=ACCENT, fg=BG, font=FONT_BOLD, relief="flat",
            padx=16, pady=8, cursor="hand2")
        self._listen_btn.pack(side="left", padx=4)
        tk.Button(ctrl, text="⟳ New Game", command=self._new_game,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="left", padx=4)
        tk.Button(ctrl, text="↩ Undo", command=self._undo,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="left", padx=4)

        right = tk.Frame(main, bg=BG2, width=300)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        # Heard / interpreted
        tk.Label(right, text="Last heard:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(12,2))
        self._heard_var = tk.StringVar(value="—")
        tk.Label(right, textvariable=self._heard_var, bg=BG3, fg=FG,
                 font=("Consolas",16), pady=8).pack(fill="x", padx=8)

        tk.Label(right, text="Interpreted as:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(8,2))
        self._interp_var = tk.StringVar(value="—")
        tk.Label(right, textvariable=self._interp_var, bg=BG3, fg=ACCENT,
                 font=("Segoe UI",20), pady=8).pack(fill="x", padx=8)

        # Status / log
        self._status_var = tk.StringVar(value="Checking dependencies…")
        tk.Label(right, textvariable=self._status_var, bg=BG2, fg=YELLOW,
                 font=FONT_SMALL, wraplength=270,
                 justify="left").pack(padx=8, pady=8, anchor="w")

        # Move log
        tk.Label(right, text="Move log:", bg=BG2, fg=MUTED,
                 font=FONT_SMALL).pack(anchor="w", padx=8, pady=(4,0))
        self._log = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG, font=FONT_MONO,
            height=8, wrap="word", relief="flat", state="disabled")
        self._log.pack(fill="both", expand=True, padx=8, pady=4)

        # How to speak
        tk.Label(right,
                 text="Examples:\n"
                      '"e4"  or  "pawn e4"\n'
                      '"knight f3"  or  "horse f3"\n'
                      '"castle kingside"  or  "O-O"\n'
                      '"queen takes d5"\n'
                      '"undo"  to take back a move',
                 bg=BG2, fg=MUTED, font=("Segoe UI",8,"italic"),
                 justify="left").pack(padx=8, pady=4, anchor="w")

    def _new_game(self):
        self._board = chess.Board()
        self.board_widget.set_board(self._board)

    def _undo(self):
        if self._board.move_stack:
            self._board.pop()
            self.board_widget.set_board(self._board)

    def _manual_move(self, move: chess.Move):
        sound_move()

    def _toggle_listen(self):
        if not self._sr_ok:
            self._check_deps()
            return
        self._listening = not self._listening
        if self._listening:
            self._listen_btn.config(text="⏹  Stop", bg=RED, fg="white")
            self._status_var.set("Listening… speak your move now.")
            threading.Thread(target=self._listen_loop,
                             daemon=True).start()
        else:
            self._listen_btn.config(text="🎙  Listen", bg=ACCENT, fg=BG)
            self._status_var.set("Stopped listening.")

    def _listen_loop(self):
        try:
            import speech_recognition as sr
            r  = sr.Recognizer()
            r.energy_threshold = 300
            r.dynamic_energy_threshold = True
            with sr.Microphone() as source:
                r.adjust_for_ambient_noise(source, duration=0.3)
                while self._listening:
                    try:
                        audio = r.listen(source, timeout=3,
                                         phrase_time_limit=4)
                        text  = r.recognize_google(audio).lower().strip()
                        self.after(0, lambda t=text: self._process_speech(t))
                    except sr.WaitTimeoutError:
                        pass
                    except sr.UnknownValueError:
                        self.after(0, lambda: self._status_var.set(
                            "Didn't catch that — try again."))
                    except Exception as e:
                        self.after(0, lambda ex=e: self._status_var.set(
                            f"Error: {ex}"))
        except Exception as e:
            self.after(0, lambda ex=e: (
                self._status_var.set(f"Microphone error: {ex}"),
                self._listen_btn.config(text="🎙  Listen", bg=ACCENT, fg=BG),
            ))
            self._listening = False

    def _process_speech(self, text: str):
        self._heard_var.set(f'"{text}"')
        move = self._parse_speech(text)
        if move:
            self._interp_var.set(self._board.san(move)
                                  if move in self._board.legal_moves else move.uci())
            if move in self._board.legal_moves:
                self._board.push(move)
                self.board_widget.set_board(self._board, move)
                sound_move()
                self._log_move(text, self._board.peek())
                self._status_var.set("Move played! Listening…")
            else:
                self._status_var.set(
                    f"Parsed '{text}' but move is illegal. Try again.")
        elif text in ("undo","take back","go back"):
            self._undo()
            self._status_var.set("Undone. Listening…")
        else:
            self._interp_var.set("?")
            self._status_var.set(
                f"Could not parse '{text}'. "
                "Try 'e4', 'knight f3', or 'castle kingside'.")

    def _parse_speech(self, text: str):
        """Convert spoken text to a chess.Move."""
        text = (text.replace("takes","").replace("to","")
                    .replace("captures","").replace("-","").strip())

        # Castling
        if any(x in text for x in ("castle kingside","king side","o o","0 0","short")):
            for mv in self._board.legal_moves:
                if self._board.is_kingside_castling(mv):
                    return mv
        if any(x in text for x in ("castle queenside","queen side","o o o","long")):
            for mv in self._board.legal_moves:
                if self._board.is_queenside_castling(mv):
                    return mv

        # Replace phonetic alphabet
        for word, letter in self.SQUARE_WORDS.items():
            text = text.replace(word, letter)

        # Find piece prefix
        piece_prefix = ""
        for word, prefix in self.PIECE_WORDS.items():
            if word in text:
                piece_prefix = prefix
                text = text.replace(word, "").strip()
                break

        # Find two characters that form a square (e.g. "e 4" -> "e4")
        import re
        tokens = text.split()
        square = ""
        for tok in tokens:
            tok = tok.strip()
            if re.match(r"^[a-h][1-8]$", tok):
                square = tok
                break
        if not square:
            # Try to extract from concatenated text
            m = re.search(r"[a-h][1-8]", text.replace(" ",""))
            if m:
                square = m.group()

        if not square:
            return None

        # Find legal move matching piece+destination
        target = chess.parse_square(square)
        for mv in self._board.legal_moves:
            piece = self._board.piece_at(mv.from_square)
            if piece is None: continue
            if mv.to_square != target: continue
            if piece_prefix:
                expected = {
                    "n":chess.KNIGHT,"b":chess.BISHOP,"r":chess.ROOK,
                    "q":chess.QUEEN,"k":chess.KING
                }.get(piece_prefix)
                if expected and piece.piece_type != expected:
                    continue
            return mv
        return None

    def _log_move(self, speech: str, move: chess.Move):
        san = ""
        try:
            b = self._board.copy(); b.pop()
            san = b.san(move)
        except Exception:
            san = move.uci()
        self._log.config(state="normal")
        self._log.insert("end", f'"{speech}" → {san}\n')
        self._log.see("end")
        self._log.config(state="disabled")


# ══════════════════════════════════════════════════════════════════════
# POSITION EDITOR TAB
# ══════════════════════════════════════════════════════════════════════

class PositionEditorTab(ttk.Frame):
    """
    Drag pieces onto a blank (or starting) board to set up any position.
    Then send it to any other tab for analysis, tablebase, etc.
    """

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._board    = chess.Board()
        self._placing  = None    # (piece_type, colour) being placed
        self._erasing  = False
        self._build()

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="🎲  Position Editor", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        board_col = tk.Frame(main, bg=BG)
        board_col.pack(side="left")

        # Piece palette above board
        palette = tk.Frame(board_col, bg=BG2)
        palette.pack(fill="x", pady=(0,4))

        self._palette_btns: dict = {}
        for colour, cname in [(chess.WHITE,"White"),(chess.BLACK,"Black")]:
            row = tk.Frame(palette, bg=BG2)
            row.pack(fill="x", padx=4, pady=2)
            tk.Label(row, text=f"{cname}:", bg=BG2, fg=FG2,
                     font=FONT_SMALL, width=6).pack(side="left")
            for pt in (chess.KING, chess.QUEEN, chess.ROOK,
                        chess.BISHOP, chess.KNIGHT, chess.PAWN):
                sym = PIECE_UNICODE[(pt, colour)]
                fg  = "#FFFFFF" if colour==chess.WHITE else "#1A120B"
                btn = tk.Button(
                    row, text=sym,
                    font=("Segoe UI Symbol", 18),
                    bg=BG3, fg=fg,
                    relief="flat", padx=6, pady=2,
                    cursor="hand2",
                    command=lambda p=pt, c=colour: self._select_piece(p, c))
                btn.pack(side="left", padx=2)
                self._palette_btns[(pt,colour)] = btn

        # Erase button
        tk.Button(palette, text="✕ Erase", command=self._select_erase,
                  bg=RED, fg="white", font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=8)

        # Board (click to place)
        self.board_canvas = tk.Canvas(
            board_col, width=576, height=576,
            bg=BG, highlightthickness=2, highlightbackground=BG3)
        self.board_canvas.pack()
        self.board_canvas.bind("<Button-1>",        self._on_click)
        self.board_canvas.bind("<B1-Motion>",       self._on_drag)
        self._draw_board()

        # Under board: FEN display + controls
        fen_frame = tk.Frame(board_col, bg=BG)
        fen_frame.pack(fill="x", pady=4)
        self._fen_var = tk.StringVar(value=self._board.fen())
        fen_entry = tk.Entry(fen_frame, textvariable=self._fen_var,
                             bg=BG3, fg=FG, font=("Consolas",9),
                             relief="flat", insertbackground=FG)
        fen_entry.pack(side="left", fill="x", expand=True, padx=(0,4))
        tk.Button(fen_frame, text="Apply", command=self._apply_fen,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=6, cursor="hand2").pack(side="left")

        btn_row = tk.Frame(board_col, bg=BG)
        btn_row.pack(fill="x", pady=4)
        for txt, cmd in [("Starting Position", self._set_start),
                          ("Clear Board",       self._clear),
                          ("Flip",              self._flip)]:
            tk.Button(btn_row, text=txt, command=cmd,
                      bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                      padx=8, cursor="hand2").pack(side="left", padx=4)

        # Right panel: send-to actions
        right = tk.Frame(main, bg=BG2, width=260)
        right.pack(side="left", fill="both", expand=True, padx=(12,0))
        right.pack_propagate(False)

        tk.Label(right, text="Send this position to:",
                 bg=BG2, fg=ACCENT, font=FONT_BOLD).pack(padx=8, pady=(16,8), anchor="w")

        for lbl, tab_name in [
            ("🔍  Analyse", "AnalyseTab"),
            ("⚡  Tablebase Lookup", "TablebaseTab"),
            ("📊  Opening Explorer", "OpeningExplorerTab"),
            ("🎯  Blunder Predictor", "PredictTab"),
            ("🌡  Heatmap", "HeatmapTab"),
        ]:
            tk.Button(right, text=lbl,
                      command=lambda t=tab_name: self._send_to(t),
                      bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                      padx=10, pady=6, cursor="hand2",
                      anchor="w").pack(fill="x", padx=8, pady=3)

        # Turn selector
        turn_frame = tk.LabelFrame(right, text="Side to move",
                                   bg=BG2, fg=ACCENT, font=FONT_SMALL,
                                   bd=1, relief="groove")
        turn_frame.pack(fill="x", padx=8, pady=(12,4))
        self._turn_var = tk.StringVar(value="white")
        for v,l in [("white","White to move"),("black","Black to move")]:
            tk.Radiobutton(turn_frame, text=l, variable=self._turn_var,
                           value=v, bg=BG2, fg=FG, selectcolor=BG3,
                           font=FONT_SMALL).pack(anchor="w", padx=8, pady=3)

        tk.Label(right,
                 text="Tip: Click a piece in the palette above, "
                      "then click squares on the board to place it.\n\n"
                      "Right-click drag still draws arrows.\n"
                      "Shift-click highlights squares.",
                 bg=BG2, fg=MUTED, font=("Segoe UI",9,"italic"),
                 wraplength=230, justify="left").pack(padx=8, pady=8, anchor="w")

        self._selected_piece_lbl = tk.Label(
            right, text="No piece selected", bg=BG2, fg=MUTED,
            font=FONT_SMALL)
        self._selected_piece_lbl.pack(padx=8, anchor="w")

    # ── Board drawing ─────────────────────────────────────────────────
    SQ = 72
    _flipped = False

    def _sq_to_xy(self, sq):
        file = chess.square_file(sq)
        rank = chess.square_rank(sq)
        if self._flipped: col, row = 7-file, rank
        else:             col, row = file, 7-rank
        return col*self.SQ, row*self.SQ

    def _xy_to_sq(self, x, y):
        col, row = x//self.SQ, y//self.SQ
        if self._flipped: file, rank = 7-col, row
        else:             file, rank = col, 7-row
        if 0<=file<=7 and 0<=rank<=7:
            return chess.square(file, rank)
        return None

    def _draw_board(self):
        self.board_canvas.delete("all")
        pf = ("Segoe UI Symbol", int(self.SQ*0.58))
        lf = ("Segoe UI", 7)
        files = "abcdefgh"
        for rank in range(8):
            for file in range(8):
                sq  = chess.square(file, rank)
                x, y = self._sq_to_xy(sq)
                is_light = (rank+file)%2==1
                col = LIGHT_SQ if is_light else DARK_SQ
                # Highlight selected piece type on board
                piece = self._board.piece_at(sq)
                self.board_canvas.create_rectangle(
                    x, y, x+self.SQ, y+self.SQ, fill=col, outline="")
                if piece:
                    sym = PIECE_UNICODE.get((piece.piece_type,piece.color),"")
                    fg  = "#FFFFFF" if piece.color==chess.WHITE else "#1A120B"
                    self.board_canvas.create_text(
                        x+self.SQ//2+1, y+self.SQ//2+2,
                        text=sym, font=pf, fill="#333333")
                    self.board_canvas.create_text(
                        x+self.SQ//2, y+self.SQ//2,
                        text=sym, font=pf, fill=fg)
                # Labels
                if rank==0:
                    self.board_canvas.create_text(
                        x+self.SQ-5, y+self.SQ-5, text=files[file],
                        font=lf, anchor="se",
                        fill=DARK_SQ if is_light else LIGHT_SQ)
                if file==0:
                    self.board_canvas.create_text(
                        x+5, y+5, text=str(rank+1),
                        font=lf, anchor="nw",
                        fill=LIGHT_SQ if is_light else DARK_SQ)
        self._update_fen()

    def _update_fen(self):
        try:
            self._fen_var.set(self._board.fen())
        except Exception:
            pass

    # ── Interaction ───────────────────────────────────────────────────

    def _select_piece(self, pt: int, colour: chess.Color):
        self._placing = (pt, colour)
        self._erasing = False
        sym   = PIECE_UNICODE.get((pt,colour),"")
        cname = "White" if colour==chess.WHITE else "Black"
        pname = chess.piece_name(pt).capitalize()
        self._selected_piece_lbl.config(
            text=f"Placing: {sym} {cname} {pname}", fg=ACCENT)
        # Highlight selected button
        for key, btn in self._palette_btns.items():
            btn.config(bg=ACCENT if key==(pt,colour) else BG3)

    def _select_erase(self):
        self._placing = None
        self._erasing = True
        self._selected_piece_lbl.config(text="Erasing mode", fg=RED)
        for btn in self._palette_btns.values():
            btn.config(bg=BG3)

    def _on_click(self, event):
        sq = self._xy_to_sq(event.x, event.y)
        if sq is None: return
        self._place_or_erase(sq)

    def _on_drag(self, event):
        sq = self._xy_to_sq(event.x, event.y)
        if sq is not None:
            self._place_or_erase(sq)

    def _place_or_erase(self, sq: int):
        if self._erasing:
            self._board.remove_piece_at(sq)
        elif self._placing:
            pt, colour = self._placing
            self._board.set_piece_at(sq, chess.Piece(pt, colour))
        else:
            return
        self._draw_board()

    def _set_start(self):
        self._board = chess.Board()
        self._draw_board()

    def _clear(self):
        self._board = chess.Board(None)   # empty board
        self._draw_board()

    def _flip(self):
        self._flipped = not self._flipped
        self._draw_board()

    def _apply_fen(self):
        try:
            self._board = chess.Board(self._fen_var.get().strip())
            self._draw_board()
        except Exception:
            messagebox.showerror("Invalid FEN","That FEN string is not valid.")

    def _send_to(self, tab_name: str):
        """Push current FEN into the target tab."""
        try:
            app = self.winfo_toplevel()
            if not hasattr(app, "_tab_frames"): return
            target = app._tab_frames.get(tab_name)
            if not target: return
            fen = self._board.fen()
            # Set turn
            if self._turn_var.get() == "black":
                parts = fen.split()
                if len(parts) >= 2: parts[1] = "b"
                fen = " ".join(parts)
            # Push FEN into target
            if hasattr(target, "_fen_var"):
                target._fen_var.set(fen)
            if hasattr(target, "board_widget"):
                try:
                    b = chess.Board(fen)
                    target.board_widget.set_board(b)
                    target._board = b
                except Exception:
                    pass
            # Navigate to target tab
            app._show_tab(tab_name)
        except Exception as e:
            messagebox.showerror("Error", str(e))


# ══════════════════════════════════════════════════════════════════════
# ENTRY POINT — must be last line so every class above is defined
# ══════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    app = ChessApp()
    app.mainloop()


# ══════════════════════════════════════════════════════════════════════
# POST-GAME REVIEW TAB
# ══════════════════════════════════════════════════════════════════════

class PostGameReviewTab(ttk.Frame):
    """Full narrative post-game review powered by ai_analysis.py."""

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._review  = None
        self._queue   = queue.Queue()
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="📝  Post-Game Review", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Load last game", command=self._load_last,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)
        tk.Button(toolbar, text="Load PGN file…", command=self._load_pgn,
                  bg=BG3, fg=FG, font=FONT_SMALL, relief="flat",
                  padx=8, cursor="hand2").pack(side="right", padx=4, pady=6)

        # Stats cards
        self._cards = tk.Frame(self, bg=BG)
        self._cards.pack(fill="x", padx=12, pady=(8,4))

        # Main narrative
        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=(0,8))

        left = tk.Frame(body, bg=BG2, width=340)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)

        tk.Label(left, text="Coach Arthur's Review", bg=BG2,
                 fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=10, pady=(10,4))
        self._narrative = scrolledtext.ScrolledText(
            left, bg="#0d1a0d", fg="#a6e3a1",
            font=("Segoe UI", 10, "italic"),
            wrap="word", relief="flat", state="disabled")
        self._narrative.pack(fill="both", expand=True, padx=8, pady=(0,8))

        right = tk.Frame(body, bg=BG2)
        right.pack(side="left", fill="both", expand=True, padx=(8,0))

        tk.Label(right, text="Key Moments", bg=BG2,
                 fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=10, pady=(10,4))
        self._moments = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG,
            font=FONT_SMALL, wrap="word", relief="flat", state="disabled")
        self._moments.pack(fill="both", expand=True, padx=8, pady=(0,4))

        self._status_var = tk.StringVar(
            value="Load a game to generate your post-game review.")
        tk.Label(self, textvariable=self._status_var,
                 bg=BG, fg=MUTED, font=FONT_SMALL).pack(pady=4)

    def _load_last(self):
        """Load last game from autosave.json and analyse it."""
        data = autosave_read()
        moves = data.get("moves", [])
        if not moves:
            self._status_var.set(
                "No saved game found. Play a game in the Play tab first.")
            return
        self._status_var.set("Analysing with Stockfish… this may take a moment.")
        threading.Thread(target=self._analyse_moves,
                         args=(moves, data.get("opening","")),
                         daemon=True).start()

    def _load_pgn(self):
        path = filedialog.askopenfilename(
            filetypes=[("PGN","*.pgn"),("All","*.*")])
        if not path: return
        try:
            import chess.pgn, io as _io
            game = chess.pgn.read_game(_io.StringIO(open(path).read()))
            if not game:
                messagebox.showerror("Error","Could not parse PGN."); return
            moves = [m.uci() for m in game.mainline_moves()]
            opening = game.headers.get("Opening","")
            self._status_var.set("Analysing…")
            threading.Thread(target=self._analyse_moves,
                             args=(moves, opening), daemon=True).start()
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _analyse_moves(self, moves: list, opening: str):
        try:
            from engine import StockfishEngine
            from classifier import annotate_game
            import chess.pgn, io as _io
            b    = chess.Board()
            game = chess.pgn.Game()
            node = game
            for uci in moves:
                mv   = chess.Move.from_uci(uci)
                node = node.add_variation(mv)
            path = CFG.get("stockfish_path","").strip() or "stockfish"
            with StockfishEngine(path=path) as eng:
                anns = annotate_game(game, eng, depth=14)
            self._queue.put(("anns", anns, opening))
        except Exception as e:
            self._queue.put(("error", str(e)))

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "anns":
                    _, anns, opening = msg
                    self._generate_review(anns, opening)
                elif msg[0] == "review":
                    _, review = msg
                    self._display(review)
                elif msg[0] == "error":
                    self._status_var.set(f"Error: {msg[1]}")
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _generate_review(self, anns, opening):
        self._status_var.set("Generating review with Coach Arthur…")
        api_key = CFG.get("anthropic_api_key","")
        def _bg():
            from ai_analysis import post_game_review
            rev = post_game_review(anns, "unknown", opening, api_key=api_key)
            self._queue.put(("review", rev))
        threading.Thread(target=_bg, daemon=True).start()

    def _display(self, review: dict):
        self._review = review
        # Stats cards
        for w in self._cards.winfo_children():
            w.destroy()
        cards = [
            ("Accuracy",   f"{review['accuracy']}%",  ACCENT),
            ("Avg CPL",    str(review['avg_cpl']),     YELLOW),
            ("Blunders",   str(review['blunders']),    RED   if review['blunders'] else GREEN),
            ("Mistakes",   str(review['mistakes']),    YELLOW if review['mistakes'] else GREEN),
            ("Worst move", review['worst_move'],       RED),
            ("Result",     review['result'].upper(),   GREEN if review['result']=="win" else RED if review['result']=="loss" else YELLOW),
        ]
        for label, value, col in cards:
            f = tk.Frame(self._cards, bg=BG3, padx=10, pady=8)
            f.pack(side="left", padx=4, expand=True, fill="x")
            tk.Label(f, text=value, bg=BG3, fg=col,
                     font=("Segoe UI", 16, "bold")).pack()
            tk.Label(f, text=label, bg=BG3, fg=FG2, font=FONT_SMALL).pack()

        # Narrative
        self._narrative.config(state="normal")
        self._narrative.delete("1.0","end")
        self._narrative.insert("end", review["narrative"])
        self._narrative.config(state="disabled")

        # Key moments
        self._moments.config(state="normal")
        self._moments.delete("1.0","end")
        moments = []
        if review.get("opening"):
            moments.append(f"Opening: {review['opening']}")
        if review.get("worst_move") and review["worst_move"] != "—":
            moments.append(
                f"Worst move: {review['worst_move']} "
                f"(-{review['worst_cpl']} centipawns)")
        if review.get("best_move") and review["best_move"] != "—":
            moments.append(f"Best move: {review['best_move']}")
        self._moments.insert("end", "\n\n".join(moments) or "No key moments identified.")
        self._moments.config(state="disabled")
        self._status_var.set("Review complete. Coach Arthur has analysed your game.")

        # Speak the review
        try:
            coach = get_voice_coach()
            coach.speak(review["narrative"][:280])
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════
# LESSON PLANS TAB
# ══════════════════════════════════════════════════════════════════════

class LessonTab(ttk.Frame):
    """Structured chess lessons with explanations, key ideas, and drills."""

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._lesson  = None
        self._queue   = queue.Queue()
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="📖  Lesson Plans", font=FONT_LG,
                 bg=BG2, fg=FG).pack(side="left", padx=8)

        # Topic selector
        sel_frame = tk.Frame(self, bg=BG2)
        sel_frame.pack(fill="x", padx=8, pady=4)
        tk.Label(sel_frame, text="Topic:", bg=BG2, fg=FG2,
                 font=FONT_SMALL).pack(side="left")
        from ai_analysis import get_lesson_topics
        self._topic_var = tk.StringVar(value=get_lesson_topics()[0])
        ttk.Combobox(sel_frame, textvariable=self._topic_var,
                     values=get_lesson_topics(), width=28,
                     state="readonly").pack(side="left", padx=6)
        tk.Button(sel_frame, text="▶  Load Lesson", command=self._load_lesson,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="left", padx=4)
        tk.Label(sel_frame,
                 text="[AI-enhanced with API key — or excellent built-in content without one]",
                 bg=BG2, fg=MUTED, font=("Segoe UI",8,"italic")).pack(side="left", padx=8)

        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=12, pady=(4,8))

        # Left: lesson content
        left = tk.Frame(main, bg=BG2, width=480)
        left.pack(side="left", fill="both", expand=True)
        left.pack_propagate(False)

        self._title_lbl = tk.Label(left, text="Select a topic above",
                                    bg=BG2, fg=ACCENT, font=("Segoe UI", 14, "bold"))
        self._title_lbl.pack(anchor="w", padx=10, pady=(10,4))
        self._intro_lbl = tk.Label(left, text="", bg=BG2, fg=FG2,
                                    font=("Segoe UI", 10, "italic"),
                                    wraplength=440, justify="left")
        self._intro_lbl.pack(anchor="w", padx=10, pady=(0,8))

        # Key ideas accordion
        self._ideas_frame = tk.Frame(left, bg=BG2)
        self._ideas_frame.pack(fill="x", padx=8)

        # Practice drills
        tk.Label(left, text="Practice Drills:", bg=BG2, fg=ACCENT,
                 font=FONT_BOLD).pack(anchor="w", padx=10, pady=(12,4))
        self._practice_text = scrolledtext.ScrolledText(
            left, bg=BG3, fg=FG, font=FONT_SMALL,
            height=5, wrap="word", relief="flat", state="disabled")
        self._practice_text.pack(fill="x", padx=8, pady=(0,4))

        # Summary
        self._summary_frame = tk.Frame(left, bg="#1a2a1a", relief="groove", bd=1)
        self._summary_frame.pack(fill="x", padx=8, pady=4)
        self._summary_lbl = tk.Label(self._summary_frame, text="",
                                      bg="#1a2a1a", fg="#a6e3a1",
                                      font=("Segoe UI",10,"italic"),
                                      wraplength=440, justify="left",
                                      padx=10, pady=8)
        self._summary_lbl.pack(fill="x")

        # Right: lesson index
        right = tk.Frame(main, bg=BG2, width=220)
        right.pack(side="left", fill="y", padx=(8,0))
        right.pack_propagate(False)

        tk.Label(right, text="All Lessons", bg=BG2, fg=ACCENT,
                 font=FONT_BOLD).pack(padx=8, pady=(10,4), anchor="w")
        from ai_analysis import get_lesson_topics
        self._topic_list = tk.Listbox(right, bg=BG3, fg=FG, font=FONT_SMALL,
                                       selectbackground="#4A7C3F",
                                       selectforeground="white",
                                       relief="flat", activestyle="none")
        for t in get_lesson_topics():
            self._topic_list.insert("end", t)
        self._topic_list.pack(fill="both", expand=True, padx=4, pady=4)
        self._topic_list.bind("<<ListboxSelect>>", self._on_list_select)

        self._status_var = tk.StringVar(value="")
        tk.Label(self, textvariable=self._status_var,
                 bg=BG, fg=MUTED, font=FONT_SMALL).pack(pady=2)

    def _on_list_select(self, _):
        sel = self._topic_list.curselection()
        if sel:
            from ai_analysis import get_lesson_topics
            topic = get_lesson_topics()[sel[0]]
            self._topic_var.set(topic)
            self._load_lesson()

    def _load_lesson(self):
        topic = self._topic_var.get()
        self._status_var.set(f"Loading lesson: {topic}…")
        api_key = CFG.get("anthropic_api_key","")
        def _bg():
            from ai_analysis import generate_lesson
            lesson = generate_lesson(topic, api_key=api_key)
            self._queue.put(("lesson", lesson))
        threading.Thread(target=_bg, daemon=True).start()

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "lesson":
                    self._display(msg[1])
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _display(self, lesson: dict):
        self._lesson = lesson
        self._title_lbl.config(text=lesson["title"])
        self._intro_lbl.config(text=lesson.get("intro",""))

        # Key ideas
        for w in self._ideas_frame.winfo_children():
            w.destroy()
        for i, idea in enumerate(lesson.get("key_ideas",[]), 1):
            box = tk.Frame(self._ideas_frame, bg=BG3, relief="flat")
            box.pack(fill="x", pady=3)
            tk.Label(box, text=f"  {i}. {idea.get('name','')}",
                     bg=BG3, fg=ACCENT, font=FONT_BOLD,
                     anchor="w").pack(fill="x", padx=8, pady=(6,2))
            tk.Label(box, text=idea.get("text",""),
                     bg=BG3, fg=FG2, font=FONT_SMALL,
                     wraplength=440, justify="left",
                     anchor="w").pack(fill="x", padx=16, pady=(0,6))

        # Practice
        self._practice_text.config(state="normal")
        self._practice_text.delete("1.0","end")
        for drill in lesson.get("practice",[]):
            self._practice_text.insert("end", f"  •  {drill}\n")
        self._practice_text.config(state="disabled")

        # Summary
        self._summary_lbl.config(text=lesson.get("summary",""))

        # Speak intro
        try:
            intro = lesson.get("intro","")
            if intro:
                get_voice_coach().speak(f"Today's lesson: {lesson['title']}. {intro[:120]}")
        except Exception:
            pass
        self._status_var.set(f"Lesson loaded: {lesson['title']}")


# ══════════════════════════════════════════════════════════════════════
# PATTERN RECOGNITION TAB
# ══════════════════════════════════════════════════════════════════════

class PatternTab(ttk.Frame):
    """Identifies recurring mistake patterns from the player's game history."""

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._queue = queue.Queue()
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="🔬  Pattern Recognition",
                 font=FONT_LG, bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Analyse my mistakes",
                  command=self._analyse,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=8)

        left = tk.Frame(body, bg=BG2, width=400)
        left.pack(side="left", fill="both", expand=True)
        left.pack_propagate(False)

        tk.Label(left, text="Coach's Assessment", bg=BG2,
                 fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=10, pady=(10,4))
        self._summary_text = scrolledtext.ScrolledText(
            left, bg="#0d1a0d", fg="#a6e3a1",
            font=("Segoe UI",10,"italic"), height=5,
            wrap="word", relief="flat", state="disabled")
        self._summary_text.pack(fill="x", padx=8, pady=(0,8))

        tk.Label(left, text="Identified Patterns", bg=BG2,
                 fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=10, pady=(0,4))
        self._patterns_frame = tk.Frame(left, bg=BG2)
        self._patterns_frame.pack(fill="both", expand=True, padx=8)

        right = tk.Frame(body, bg=BG2, width=260)
        right.pack(side="left", fill="y", padx=(8,0))
        right.pack_propagate(False)

        tk.Label(right, text="Mistake Statistics",
                 bg=BG2, fg=ACCENT, font=FONT_BOLD).pack(
            anchor="w", padx=10, pady=(10,4))
        self._stats_frame = tk.Frame(right, bg=BG2)
        self._stats_frame.pack(fill="x", padx=8)

        tk.Label(right, text="Recommended Drills",
                 bg=BG2, fg=ACCENT, font=FONT_BOLD).pack(
            anchor="w", padx=10, pady=(12,4))
        self._drills_text = scrolledtext.ScrolledText(
            right, bg=BG3, fg=FG2, font=FONT_SMALL,
            height=8, wrap="word", relief="flat", state="disabled")
        self._drills_text.pack(fill="x", padx=8, pady=(0,4))

        self._status_var = tk.StringVar(
            value="Press 'Analyse my mistakes' to identify your patterns.")
        tk.Label(self, textvariable=self._status_var,
                 bg=BG, fg=MUTED, font=FONT_SMALL).pack(pady=4)

    def _analyse(self):
        self._status_var.set("Analysing your mistake history…")
        api_key = CFG.get("anthropic_api_key","")
        def _bg():
            from features import MistakeDB, StatsDB
            from ai_analysis import pattern_recognition
            mdb    = MistakeDB()
            sdb    = StatsDB.load()
            result = pattern_recognition(mdb, sdb, api_key=api_key)
            self._queue.put(("result", result))
        threading.Thread(target=_bg, daemon=True).start()

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "result":
                    self._display(msg[1])
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _display(self, result: dict):
        # Summary
        self._summary_text.config(state="normal")
        self._summary_text.delete("1.0","end")
        self._summary_text.insert("end", result.get("summary",""))
        self._summary_text.config(state="disabled")

        # Pattern cards
        for w in self._patterns_frame.winfo_children():
            w.destroy()
        patterns = result.get("patterns",[])
        if not patterns:
            tk.Label(self._patterns_frame,
                     text="No patterns identified yet.\nPlay more games with Coach Mode on.",
                     bg=BG2, fg=MUTED, font=FONT_SMALL,
                     justify="left").pack(anchor="w", pady=8)
        for i, p in enumerate(patterns):
            card = tk.Frame(self._patterns_frame, bg=BG3, relief="flat")
            card.pack(fill="x", pady=4)
            tk.Label(card,
                     text=f"  {i+1}. {p['name']}",
                     bg=BG3, fg=RED, font=FONT_BOLD,
                     anchor="w").pack(fill="x", padx=8, pady=(6,2))
            tk.Label(card, text=p.get("detail",""),
                     bg=BG3, fg=FG, font=FONT_SMALL,
                     wraplength=360, justify="left",
                     anchor="w").pack(fill="x", padx=16, pady=(0,6))

        # Stats
        for w in self._stats_frame.winfo_children():
            w.destroy()
        stats = result.get("stats",{})
        for label, value, col in [
            ("Total saved", stats.get("total_mistakes",0), FG),
            ("Blunders",    stats.get("blunders",0),       RED),
            ("Mistakes",    stats.get("mistakes",0),       YELLOW),
            ("Worst phase", stats.get("worst_phase","?"),  ACCENT),
        ]:
            row = tk.Frame(self._stats_frame, bg=BG2)
            row.pack(fill="x", pady=2)
            tk.Label(row, text=label+":", bg=BG2, fg=FG2,
                     font=FONT_SMALL, width=14, anchor="w").pack(side="left")
            tk.Label(row, text=str(value), bg=BG2, fg=col,
                     font=FONT_BOLD).pack(side="left")

        # Drills
        self._drills_text.config(state="normal")
        self._drills_text.delete("1.0","end")
        for rec in result.get("recommendations",[]):
            self._drills_text.insert("end", f"  •  {rec}\n\n")
        self._drills_text.config(state="disabled")

        self._status_var.set(
            f"Analysis complete — {len(patterns)} pattern(s) identified.")
        try:
            summary = result.get("summary","")
            if summary:
                get_voice_coach().speak(summary[:200])
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════
# OPENING PREP REPORT TAB
# ══════════════════════════════════════════════════════════════════════

class OpeningPrepTab(ttk.Frame):
    """Opening preparation report based on game history."""

    def __init__(self, master):
        super().__init__(master, style="Dark.TFrame")
        self._queue = queue.Queue()
        self._build()
        _safe_after(self, 200, self._poll)

    def _build(self):
        toolbar = tk.Frame(self, bg=BG2)
        toolbar.pack(fill="x", padx=8, pady=(8,0))
        tk.Label(toolbar, text="📈  Opening Prep Report",
                 font=FONT_LG, bg=BG2, fg=FG).pack(side="left", padx=8)
        tk.Button(toolbar, text="Generate Report",
                  command=self._generate,
                  bg=ACCENT, fg=BG, font=FONT_SMALL, relief="flat",
                  padx=10, cursor="hand2").pack(side="right", padx=4, pady=6)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=8)

        left = tk.Frame(body, bg=BG2)
        left.pack(side="left", fill="both", expand=True)

        # Coach narrative
        tk.Label(left, text="Coach's Opening Report", bg=BG2,
                 fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=10, pady=(10,4))
        self._report_text = scrolledtext.ScrolledText(
            left, bg="#0d1a0d", fg="#a6e3a1",
            font=("Segoe UI",10,"italic"), height=6,
            wrap="word", relief="flat", state="disabled")
        self._report_text.pack(fill="x", padx=8, pady=(0,8))

        # Recommendations
        tk.Label(left, text="Recommendations", bg=BG2,
                 fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=10, pady=(0,4))
        self._recs_frame = tk.Frame(left, bg=BG2)
        self._recs_frame.pack(fill="x", padx=8, pady=(0,8))

        # Stats table
        tk.Label(left, text="Opening Statistics", bg=BG2,
                 fg=ACCENT, font=FONT_BOLD).pack(anchor="w", padx=10, pady=(0,4))
        cols = ("Opening","Games","Win%","Acc%","Blunders/g")
        self.stats_tree = ttk.Treeview(left, columns=cols,
                                        show="headings", height=8)
        ws = {"Opening":200,"Games":60,"Win%":60,"Acc%":60,"Blunders/g":90}
        for col in cols:
            self.stats_tree.heading(col, text=col)
            self.stats_tree.column(col, width=ws[col], anchor="center")
        self.stats_tree.pack(fill="x", padx=8, pady=(0,4))

        # Best / worst badges
        self._badges = tk.Frame(body, bg=BG2, width=220)
        self._badges.pack(side="left", fill="y", padx=(8,0))
        self._badges.pack_propagate(False)
        self._badge_title = tk.Label(self._badges, text="Your Openings",
                                      bg=BG2, fg=ACCENT, font=FONT_BOLD)
        self._badge_title.pack(anchor="w", padx=10, pady=(10,4))

        self._status_var = tk.StringVar(
            value="Press 'Generate Report' to analyse your opening performance.")
        tk.Label(self, textvariable=self._status_var,
                 bg=BG, fg=MUTED, font=FONT_SMALL).pack(pady=4)

    def _generate(self):
        self._status_var.set("Analysing your game history…")
        api_key = CFG.get("anthropic_api_key","")
        def _bg():
            from features import StatsDB
            from ai_analysis import opening_prep_report
            sdb    = StatsDB.load()
            result = opening_prep_report(sdb, api_key=api_key)
            self._queue.put(("result", result))
        threading.Thread(target=_bg, daemon=True).start()

    def _poll(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if msg[0] == "result":
                    self._display(msg[1])
        except queue.Empty:
            pass
        _safe_after(self, 200, self._poll)

    def _display(self, result: dict):
        # Narrative
        self._report_text.config(state="normal")
        self._report_text.delete("1.0","end")
        self._report_text.insert("end", result.get("report",""))
        self._report_text.config(state="disabled")

        # Recommendations
        for w in self._recs_frame.winfo_children():
            w.destroy()
        for rec in result.get("recommendations",[]):
            row = tk.Frame(self._recs_frame, bg=BG3)
            row.pack(fill="x", pady=2)
            tk.Label(row, text=f"  ▸  {rec}", bg=BG3, fg=FG,
                     font=FONT_SMALL, anchor="w",
                     wraplength=400, justify="left").pack(
                fill="x", padx=8, pady=6)

        # Stats table
        self.stats_tree.delete(*self.stats_tree.get_children())
        stats = result.get("opening_stats",{})
        best  = result.get("best_opening","")
        worst = result.get("worst_opening","")
        for op, s in sorted(stats.items(),
                            key=lambda x: -x[1]["games"])[:15]:
            tag = "best" if op==best else "worst" if op==worst else ""
            self.stats_tree.insert("","end",
                values=(op[:28], s["games"],
                        f"{s['win_rate']}%",
                        f"{s['avg_accuracy']}%",
                        f"{s['avg_blunders']:.1f}"),
                tags=(tag,))
        self.stats_tree.tag_configure("best",  foreground=GREEN)
        self.stats_tree.tag_configure("worst", foreground=RED)

        # Badges
        for w in self._badges.winfo_children():
            w.destroy()
        tk.Label(self._badges, text="Your Openings",
                 bg=BG2, fg=ACCENT, font=FONT_BOLD).pack(
            anchor="w", padx=10, pady=(10,4))
        for label, op, col in [
            ("🏆 Best",  best,  GREEN),
            ("⚠  Weakest", worst, RED)
        ]:
            if op:
                f = tk.Frame(self._badges, bg=BG3)
                f.pack(fill="x", padx=8, pady=4)
                tk.Label(f, text=label, bg=BG3, fg=col,
                         font=FONT_BOLD).pack(anchor="w", padx=8, pady=(6,2))
                tk.Label(f, text=op, bg=BG3, fg=FG,
                         font=FONT_SMALL, wraplength=200,
                         justify="left").pack(anchor="w", padx=10, pady=(0,6))

        total = sum(s["games"] for s in stats.values())
        self._status_var.set(
            f"Report generated from {total} games across {len(stats)} openings.")
        try:
            report = result.get("report","")
            if report:
                get_voice_coach().speak(report[:200])
        except Exception:
            pass
