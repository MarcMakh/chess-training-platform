"""
ui_terminal.py — Rich terminal UI for the Chess Training System.

Run:  python ui_terminal.py

Features (full parity with desktop where terminal makes sense):
  PLAY     — Play vs engine (9 difficulty levels), Coach mode with voice
  TRAIN    — Puzzles, Lichess Puzzles, Endgame trainer, Spaced repetition,
              My Puzzles, Opening drill
  ANALYSE  — Game analysis, Opening explorer, Tablebase lookup, Blunder predict
  LIBRARY  — Lichess importer, Chess.com importer, Repertoire manager,
              Famous games database
  ME       — Player profile, Stats, Train blunder model
"""

import sys, chess, chess.pgn, io, json, random, os, time as _time
from pathlib import Path

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.prompt import Prompt, IntPrompt, Confirm
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TimeElapsedColumn
from rich.text import Text
from rich.rule import Rule
from rich.align import Align

console = Console()

# ── Config ────────────────────────────────────────────────────────────
CONFIG_FILE = Path(__file__).parent / "config.json"

def load_cfg():
    if CONFIG_FILE.exists():
        try: return json.loads(CONFIG_FILE.read_text())
        except Exception: pass
    return {}

def save_cfg(cfg):
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))

CFG = load_cfg()
def sf_path(): return CFG.get("stockfish_path") or "stockfish"

# ── Quality styling ───────────────────────────────────────────────────
QUALITY_STYLE = {
    "brilliant":"bold cyan","best":"bold green","good":"green",
    "inaccuracy":"yellow","mistake":"bold yellow","blunder":"bold red",
}
QUALITY_ICON = {
    "brilliant":"!!","best":"!","good":"·",
    "inaccuracy":"?!","mistake":"?","blunder":"??",
}

# ── Pieces ────────────────────────────────────────────────────────────
PIECES = {
    (chess.PAWN,   chess.WHITE):"♙",(chess.PAWN,   chess.BLACK):"♟",
    (chess.KNIGHT, chess.WHITE):"♘",(chess.KNIGHT, chess.BLACK):"♞",
    (chess.BISHOP, chess.WHITE):"♗",(chess.BISHOP, chess.BLACK):"♝",
    (chess.ROOK,   chess.WHITE):"♖",(chess.ROOK,   chess.BLACK):"♜",
    (chess.QUEEN,  chess.WHITE):"♕",(chess.QUEEN,  chess.BLACK):"♛",
    (chess.KING,   chess.WHITE):"♔",(chess.KING,   chess.BLACK):"♚",
}

# ── Board renderer ────────────────────────────────────────────────────
def render_board(board, last_move=None, blindfold=False):
    t = Table(show_header=False, show_edge=True, box=box.SQUARE,
              border_style="bold white", padding=(0,1))
    for _ in range(8):
        t.add_column(width=2, justify="center")
    for rank in range(7,-1,-1):
        row = []
        for file in range(8):
            sq       = chess.square(file, rank)
            piece    = board.piece_at(sq)
            is_light = (rank+file)%2==1
            bg       = "on grey82" if is_light else "on grey35"
            if last_move and sq in (last_move.from_square, last_move.to_square):
                bg = "on dark_goldenrod"
            if board.is_check() and piece and piece.piece_type==chess.KING \
                    and piece.color==board.turn:
                bg = "on dark_red"
            if piece and not blindfold:
                sym    = PIECES.get((piece.piece_type, piece.color),"·")
                colour = "bold white" if piece.color==chess.WHITE else "bold black"
                cell   = Text(f" {sym}", style=f"{colour} {bg}")
            elif piece and blindfold:
                cell = Text(" ·", style=f"dim {bg}")
            else:
                cell = Text("  ", style=bg)
            row.append(cell)
        t.add_row(*row)
    return t

def render_eval_bar(score, width=24):
    clamp   = max(-5, min(5, score))
    white_w = int((clamp+5)/10*width)
    bar     = (f"[white on grey85]{'█'*white_w}[/]"
               f"[black on grey20]{'█'*(width-white_w)}[/]")
    label   = f"{score:+.2f}" if abs(score)<50 else f"M{int(abs(score)-999)}"
    return f"{bar}  [cyan]{label}[/]"

# ── Difficulty ────────────────────────────────────────────────────────
DIFFICULTY_LEVELS = {
    "1":("Beginner    (~600)",    1, 8),
    "2":("Novice      (~800)",    3, 9),
    "3":("Club        (~1000)",   5,10),
    "4":("Casual      (~1200)",   7,11),
    "5":("Intermediate (~1700)", 11,14),
    "6":("Advanced    (~2000)",  14,17),
    "7":("Expert      (~2200)",  17,19),
    "8":("Master      (~2400)",  19,20),
    "9":("Maximum     (2800+)",  20,22),
}

def _pick_difficulty():
    tbl = Table(box=box.SIMPLE, show_header=False, padding=(0,2))
    tbl.add_column(style="bold cyan", width=4)
    tbl.add_column(style="white")
    for key,(label,skill,depth) in DIFFICULTY_LEVELS.items():
        tbl.add_row(f"[{key}]",f"{label}   [dim](Skill {skill}, Depth {depth})[/]")
    console.print(Panel(tbl, title="[bold]Difficulty[/]",
                        border_style="cyan", box=box.ROUNDED))
    choice = Prompt.ask("[bold cyan]Level[/]",
                        choices=list(DIFFICULTY_LEVELS.keys()), default="5")
    label, skill, depth = DIFFICULTY_LEVELS[choice]
    console.print(f"  Playing [bold cyan]{label.strip()}[/]\n")
    return skill, depth

# ══════════════════════════════════════════════════════════════════════
# MENU
# ══════════════════════════════════════════════════════════════════════

MENU_GROUPS = [
    ("PLAY",    [("1","Play vs Engine","9 difficulty levels, hints, eval, blindfold"),
                 ("2","Coach Mode","Voice coaching after every move")]),
    ("TRAIN",   [("3","Puzzles","Tactical puzzles: mate, fork, pin…"),
                 ("4","Lichess Puzzles","Real rated puzzles from Lichess database"),
                 ("5","Endgame Trainer","King+Pawn, Rook endings, Bishop/Knight drills"),
                 ("6","Spaced Repetition","Review your own blunders on a schedule"),
                 ("7","My Puzzles","Free-form drill on your mistake positions"),
                 ("8","Opening Drill","Quiz-style opening line practice")]),
    ("ANALYSE", [("9","Analyse Game","Full Stockfish annotation of a PGN"),
                 ("10","Opening Explorer","Lichess W/D/L stats for any position"),
                 ("11","Tablebase Lookup","Perfect play for ≤7 piece positions"),
                 ("12","Blunder Predict","Neural network blunder probability")]),
    ("LIBRARY", [("13","Lichess Games","Download & step through your Lichess games"),
                 ("14","Chess.com Games","Download & step through your Chess.com games"),
                 ("15","Famous Games","Replay annotated grandmaster games"),
                 ("16","Repertoire","View / export your saved opening lines")]),
    ("ME",      [("17","Player Profile","Estimated rating & weakness report"),
                 ("18","Stats","Accuracy chart and game history"),
                 ("19","Train Model","Build the neural blunder predictor"),
                 ("0","Exit","")]),
]
ALL_CHOICES = [item[0] for g in MENU_GROUPS for item in g[1]]

def show_banner():
    console.clear()
    console.print(Panel(
        Align.center(
            "[bold green]♟  Chess Engine + Training System  ♟[/]\n"
            "[dim]Terminal UI  ·  Stockfish · python-chess · PyTorch · Rich[/]"
        ), border_style="green", box=box.DOUBLE_EDGE, padding=(1,6)))

def main_menu():
    tbl = Table(box=box.SIMPLE, show_header=False, padding=(0,1))
    tbl.add_column(style="bold cyan", width=5)
    tbl.add_column(style="white",     width=22)
    tbl.add_column(style="dim",       width=44)
    for group_name, items in MENU_GROUPS:
        tbl.add_row("", f"[bold dim]{group_name}[/]", "")
        for num, label, desc in items:
            tbl.add_row(f" [{num}]", label, desc)
    console.print(Panel(tbl, title="[bold]Main Menu[/]",
                        border_style="cyan", box=box.ROUNDED))
    return Prompt.ask("[bold cyan]Select[/]", choices=ALL_CHOICES)

# ══════════════════════════════════════════════════════════════════════
# 1. PLAY
# ══════════════════════════════════════════════════════════════════════

def run_play():
    console.print(Rule("[bold green]Play vs Engine[/]"))
    console.print("[dim]Commands: hint · eval · undo · difficulty · flip · blindfold · quit[/]\n")
    skill, depth = _pick_difficulty()
    flipped = blindfold = False
    from engine import StockfishEngine
    engine = StockfishEngine(path=sf_path())
    engine.open()
    try: engine._engine.configure({"Skill Level": skill})
    except Exception: pass
    board = chess.Board(); last_move = None
    try:
        while not board.is_game_over():
            console.print(render_board(board, last_move, blindfold=blindfold))
            diff_label = next((v[0] for v in DIFFICULTY_LEVELS.values() if v[1]==skill),"")
            console.print(f"  [dim]Difficulty:[/] [cyan]{diff_label.strip()}[/]  "
                          f"[dim]Skill {skill} · Depth {depth}[/]"
                          +("  [dim][blindfold][/]" if blindfold else ""))
            turn = "[bold white]White[/]" if board.turn==chess.WHITE else "[bold grey50]Black[/]"
            user = Prompt.ask(f"  {turn} to move").strip().lower()
            if user=="quit": break
            elif user=="undo":
                if len(board.move_stack)>=2: board.pop(); board.pop(); last_move=None
                continue
            elif user=="hint":
                with console.status("[cyan]Calculating…[/]"):
                    best = engine.best_move(board, time_limit=1.0)
                console.print(f"  [cyan]💡[/] [bold]{board.san(best)}[/]"); continue
            elif user=="eval":
                with console.status("[cyan]Evaluating…[/]"):
                    ev = engine.analyse(board, depth=depth)[0]
                console.print(f"  {render_eval_bar(ev.score_float)}  [dim]best {ev.best_move}[/]"); continue
            elif user=="difficulty":
                skill, depth = _pick_difficulty()
                try: engine._engine.configure({"Skill Level": skill})
                except Exception: pass
                continue
            elif user=="flip":
                flipped = not flipped
                console.print(f"  Board {'flipped' if flipped else 'normal'}."); continue
            elif user=="blindfold":
                blindfold = not blindfold
                console.print(f"  Blindfold {'ON' if blindfold else 'OFF'}."); continue
            else:
                try:
                    move = board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
                    if move not in board.legal_moves: raise ValueError
                    last_move = move; board.push(move)
                except Exception:
                    console.print("[red]✗ Invalid.[/]"); continue
            if board.is_game_over(): break
            with console.status("[cyan]Engine thinking…[/]"):
                eng_move = engine.best_move(board, time_limit=1.0)
            if eng_move and eng_move in board.legal_moves:
                san = board.san(eng_move); board.push(eng_move); last_move=eng_move
                console.print(f"  [dim]Engine:[/] [bold white]{san}[/]")
    finally:
        engine.close()
    console.print(Rule())
    r = board.result()
    cols={"1-0":"bold green","0-1":"bold red","1/2-1/2":"bold yellow"}
    lbls={"1-0":"White wins ♛","0-1":"Black wins ♚","1/2-1/2":"Draw ½-½"}
    console.print(f"  [{cols.get(r,'white')}]{lbls.get(r,r)}[/]")

# ══════════════════════════════════════════════════════════════════════
# 2. COACH
# ══════════════════════════════════════════════════════════════════════

def run_coach():
    console.print(Rule("[bold green]Coach Mode[/]"))
    voice_on = Confirm.ask("Enable voice commentary?", default=True)
    skill, depth = _pick_difficulty()
    from engine import StockfishEngine
    coach = None
    if voice_on:
        try:
            from voice_coach import VoiceCoach
            coach = VoiceCoach(api_key=CFG.get("anthropic_api_key",""))
            console.print("[green]Voice ready.[/]")
        except Exception as e:
            console.print(f"[yellow]Voice unavailable: {e}[/]")
    engine = StockfishEngine(path=sf_path())
    engine.open()
    try: engine._engine.configure({"Skill Level": skill})
    except Exception: pass
    board = chess.Board(); last_move = None
    console.print("[dim]Commands: hint · eval · undo · quit[/]\n")
    try:
        while not board.is_game_over():
            console.print(render_board(board, last_move))
            turn = "[bold white]White[/]" if board.turn==chess.WHITE else "[bold grey50]Black[/]"
            user = Prompt.ask(f"  {turn} to move").strip().lower()
            if user=="quit": break
            elif user=="undo":
                if len(board.move_stack)>=2: board.pop(); board.pop(); last_move=None
                continue
            elif user=="hint":
                with console.status("[cyan]…[/]"):
                    best = engine.best_move(board, time_limit=1.0)
                console.print(f"  [cyan]💡[/] [bold]{board.san(best)}[/]"); continue
            elif user=="eval":
                with console.status("[cyan]…[/]"):
                    ev = engine.analyse(board, depth=depth)[0]
                console.print(f"  {render_eval_bar(ev.score_float)}"); continue
            else:
                try:
                    move = board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
                    if move not in board.legal_moves: raise ValueError
                except Exception:
                    console.print("[red]✗ Invalid.[/]"); continue
            if coach:
                board_before = board.copy()
                try:
                    from engine import StockfishEngine as _SF
                    from classifier import _cpl, classify_move
                    with _SF(path=sf_path()) as _e:
                        ev_b = _e.analyse(board_before, depth=10)[0]
                        _bc  = board_before.copy(); _bc.push(move)
                        ev_a = _e.analyse(_bc, depth=10)[0]
                    cpl     = _cpl(ev_b, ev_a, board_before.turn)
                    quality = classify_move(max(0,cpl), False).value
                    coach.comment_on_move(board_before, move, quality, ev_b, ev_a,
                        on_text=lambda t: console.print(f"\n  [italic green]{t}[/]\n"))
                except Exception: pass
            board.push(move); last_move=move
            if board.is_game_over(): break
            with console.status("[cyan]Engine thinking…[/]"):
                eng_move = engine.best_move(board, time_limit=1.0)
            if eng_move and eng_move in board.legal_moves:
                board_before = board.copy()
                san = board.san(eng_move); board.push(eng_move); last_move=eng_move
                console.print(f"  [dim]Engine:[/] [bold white]{san}[/]")
                if coach:
                    coach.comment_on_move(board_before, eng_move, "best",
                        is_coach_move=True,
                        on_text=lambda t: console.print(f"\n  [italic green]{t}[/]\n"))
    finally:
        engine.close()
        if coach: coach.stop()
    console.print(Rule())
    console.print(f"  Game over: [bold]{board.result()}[/]")

# ══════════════════════════════════════════════════════════════════════
# 3. BUILT-IN PUZZLES
# ══════════════════════════════════════════════════════════════════════

def run_puzzles():
    console.print(Rule("[bold green]Tactical Puzzles[/]"))
    from features import PuzzleEngine, PUZZLE_TYPES
    engine = PuzzleEngine()
    console.print(f"[dim]{len(engine._bank)} built-in puzzles[/]\n")
    diff_choice = Prompt.ask("Difficulty [1/2/3/any]", default="any")
    type_choice = Prompt.ask("Type [any/" + "/".join(PUZZLE_TYPES[:4]) + "/...]", default="any")
    diff  = int(diff_choice) if diff_choice.isdigit() else None
    ptype = None if type_choice=="any" else type_choice
    while True:
        puzzle = engine.next_puzzle(difficulty=diff, ptype=ptype)
        board  = chess.Board(puzzle["fen"])
        stars  = "★"*puzzle["diff"]
        side   = "White" if board.turn==chess.WHITE else "Black"
        console.print(Panel(f"[bold]{puzzle['type']}[/]  {stars}\n[dim]{side} to move[/]",
                            border_style="cyan"))
        console.print(render_board(board))
        for i, uci in enumerate(puzzle["moves"]):
            expected = chess.Move.from_uci(uci)
            user = Prompt.ask(f"  Move {i+1}").strip()
            if user.lower()=="hint":
                console.print(f"  [yellow]{puzzle['hint']}[/]")
                user = Prompt.ask(f"  Move {i+1}").strip()
            if user.lower()=="skip": break
            try:
                played = board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
            except Exception:
                console.print("[red]Invalid.[/]"); break
            if played==expected:
                console.print("[green]✓[/]"); board.push(played)
                if i<len(puzzle["moves"])-1:
                    opp = chess.Move.from_uci(puzzle["moves"][i+1])
                    if opp in board.legal_moves:
                        console.print(f"  [dim]Opponent:[/] {board.san(opp)}"); board.push(opp)
            else:
                exp_san = board.san(expected) if expected in board.legal_moves else uci
                console.print(f"[red]✗ Solution: [bold]{exp_san}[/][/]"); break
        else:
            console.print("[bold green]✓ Solved![/]")
        acc = f"{engine.accuracy:.0f}%" if engine.total else "—"
        console.print(f"  [green]{engine.correct}✓[/]/[red]{engine.total-engine.correct}✗[/]  "
                      f"Streak [cyan]{engine.streak}[/]  Acc {acc}")
        if not Confirm.ask("\nNext puzzle?", default=True): break

# ══════════════════════════════════════════════════════════════════════
# 4. LICHESS PUZZLES
# ══════════════════════════════════════════════════════════════════════

def run_lichess_puzzles():
    console.print(Rule("[bold green]Lichess Puzzle Database[/]"))
    PUZZLE_CACHE = Path(__file__).parent / "lichess_puzzles.json"
    puzzles = []
    if PUZZLE_CACHE.exists():
        try: puzzles = json.loads(PUZZLE_CACHE.read_text()).get("puzzles",[])
        except Exception: pass
    console.print(f"[dim]{len(puzzles)} puzzles in cache[/]")
    if not puzzles or Confirm.ask("Download fresh puzzles from Lichess?", default=not puzzles):
        rating = IntPrompt.ask("Min rating", default=1200)
        theme  = Prompt.ask("Theme [any/fork/pin/mateIn1/mateIn2/endgame/...]", default="any")
        try:
            import urllib.request
            theme_param = f"&themes={theme}" if theme!="any" else ""
            url = f"https://lichess.org/api/puzzle/batch?nb=50{theme_param}"
            req = urllib.request.Request(url, headers={"Accept":"application/json",
                                                        "User-Agent":"ChessTrainingSystem/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                new = json.loads(resp.read().decode()).get("puzzles",[])
            puzzles.extend(new); puzzles = puzzles[-500:]
            PUZZLE_CACHE.write_text(json.dumps({"puzzles":puzzles},indent=2))
            console.print(f"[green]Downloaded {len(new)} puzzles ({len(puzzles)} cached).[/]\n")
        except Exception as e:
            console.print(f"[red]Download failed: {e}[/]")
            if not puzzles: return
    random.shuffle(puzzles)
    correct = total = streak = 0
    for puz in puzzles:
        puzzle_data = puz.get("puzzle",{})
        game_data   = puz.get("game",{})
        pgn         = game_data.get("pgn","")
        ply         = puzzle_data.get("initialPly",0)
        solution    = puzzle_data.get("solution",[])
        rating2     = puzzle_data.get("rating","?")
        themes      = ", ".join(puzzle_data.get("themes",[])[:3])
        g = chess.pgn.read_game(io.StringIO(pgn))
        board = g.board() if g else chess.Board()
        if g:
            for i,mv in enumerate(g.mainline_moves()):
                if i>=ply: break
                board.push(mv)
        side = "White" if board.turn==chess.WHITE else "Black"
        console.print(Panel(f"Rating: [cyan]{rating2}[/]  Themes: [dim]{themes}[/]\n{side} to move",
                            border_style="cyan"))
        console.print(render_board(board))
        idx = 0
        while idx<len(solution):
            expected = chess.Move.from_uci(solution[idx])
            user = Prompt.ask(f"  Move {idx+1}").strip()
            if user.lower() in ("skip","quit"): break
            if user.lower()=="hint":
                hint_san = board.san(expected) if expected in board.legal_moves else solution[idx]
                console.print(f"  [yellow]Hint: {hint_san[:2]}…[/]"); continue
            try:
                played = board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
            except Exception:
                console.print("[red]Invalid.[/]"); continue
            if played==expected:
                console.print("[green]✓[/]"); board.push(played); idx+=1
                if idx<len(solution):
                    opp = chess.Move.from_uci(solution[idx])
                    if opp in board.legal_moves:
                        console.print(f"  [dim]Opponent:[/] {board.san(opp)}")
                        board.push(opp); idx+=1
            else:
                exp_san = board.san(expected) if expected in board.legal_moves else solution[idx]
                console.print(f"[red]✗ Solution: {exp_san}[/]")
                total+=1; streak=0; break
        else:
            total+=1; correct+=1; streak+=1
            console.print("[bold green]✓ Solved![/]")
        acc = f"{100*correct//total}%" if total else "—"
        console.print(f"  [green]{correct}✓[/]/[red]{total-correct}✗[/]  Streak [cyan]{streak}[/]  Acc {acc}")
        if not Confirm.ask("\nNext?", default=True): break

# ══════════════════════════════════════════════════════════════════════
# 5. ENDGAME TRAINER
# ══════════════════════════════════════════════════════════════════════

def run_endgame():
    console.print(Rule("[bold green]Endgame Trainer[/]"))
    from features import ENDGAME_POSITIONS, ENDGAME_CATEGORIES
    tbl = Table(box=box.SIMPLE, show_header=False, padding=(0,2))
    tbl.add_column(style="bold cyan", width=4); tbl.add_column()
    tbl.add_row("[0]","All categories")
    for i,cat in enumerate(ENDGAME_CATEGORIES,1): tbl.add_row(f"[{i}]", cat)
    console.print(Panel(tbl, title="Category", border_style="cyan", box=box.ROUNDED))
    cat_choice = Prompt.ask("Category",
                            choices=["0"]+[str(i) for i in range(1,len(ENDGAME_CATEGORIES)+1)],
                            default="0")
    cat_filter = None if cat_choice=="0" else ENDGAME_CATEGORIES[int(cat_choice)-1]
    pool = [p for p in ENDGAME_POSITIONS if not cat_filter or p["category"]==cat_filter]
    random.shuffle(pool)
    for position in pool:
        board    = chess.Board(position["fen"])
        solution = position["solution"]
        stars    = "★"*position["diff"]
        console.print(Panel(f"[bold]{position['category']}[/] — {position['title']}  {stars}\n"
                            f"[cyan]{position['goal']}[/]", border_style="green"))
        console.print(render_board(board))
        console.print(f"  [dim italic]{position['key_idea']}[/]\n")
        idx = 0
        while idx<len(solution):
            side = "White" if board.turn==chess.WHITE else "Black"
            user = Prompt.ask(f"  {side} to move").strip()
            if user.lower()=="hint":
                console.print(f"  [yellow]💡 {position['hint']}[/]"); continue
            if user.lower()=="solution":
                tmp = chess.Board(position["fen"]); tokens=[]
                for i,uci in enumerate(solution):
                    mv = chess.Move.from_uci(uci)
                    if i%2==0: tokens.append(f"{tmp.fullmove_number}.")
                    tokens.append(tmp.san(mv)); tmp.push(mv)
                console.print(f"  [dim]{' '.join(tokens)}[/]"); break
            if user.lower() in ("skip","quit"): break
            expected = chess.Move.from_uci(solution[idx])
            try:
                played = board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
                if played not in board.legal_moves: raise ValueError
            except Exception:
                console.print("[red]Invalid.[/]"); continue
            if played==expected:
                board.push(played); idx+=1; console.print("[green]✓[/]")
                console.print(render_board(board))
                if idx<len(solution):
                    opp = chess.Move.from_uci(solution[idx])
                    if opp in board.legal_moves:
                        console.print(f"  [dim]Response:[/] {board.san(opp)}")
                        board.push(opp); idx+=1; console.print(render_board(board))
            else:
                exp_san = board.san(expected) if expected in board.legal_moves else solution[idx]
                console.print(f"[red]✗ Expected: {exp_san}[/]  — type 'hint' for a clue")
        if idx>=len(solution): console.print("[bold green]✓ Solved![/]")
        if not Confirm.ask("\nNext position?", default=True): break

# ══════════════════════════════════════════════════════════════════════
# 6. SPACED REPETITION
# ══════════════════════════════════════════════════════════════════════

def run_spaced_repetition():
    console.print(Rule("[bold green]Spaced Repetition — Mistake Trainer[/]"))
    from features import MistakeDB
    db  = MistakeDB()
    due = db.due_today()
    console.print(f"  {db.total()} total  |  [bold cyan]{len(due)} due today[/]\n")
    if not due:
        console.print("[green]Nothing due today![/]  Come back tomorrow."); return
    random.shuffle(due)
    correct = incorrect = 0
    for item in due:
        idx = db.find_idx(item["fen"], item["best"])
        try: board = chess.Board(item["fen"])
        except Exception: continue
        side    = "White" if board.turn==chess.WHITE else "Black"
        quality = item.get("quality","blunder")
        opening = item.get("opening","")
        console.print(Panel(
            f"{side} to move  —  [bold red]{quality}[/]"
            +(f"  [dim]{opening}[/]" if opening else "")
            +f"\n[dim]You previously played: {item.get('move','?')}[/]",
            border_style="red"))
        console.print(render_board(board))
        best = item.get("best","")
        try: best_move = chess.Move.from_uci(best)
        except Exception:
            console.print("[yellow]No reference move — skipping.[/]"); continue
        user = Prompt.ask("  Your move").strip()
        try:
            played = board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
        except Exception:
            console.print("[red]Invalid.[/]"); db.record_answer(idx, False); incorrect+=1; continue
        if played==best_move:
            console.print("[bold green]✓ Correct![/]"); db.record_answer(idx, True); correct+=1
        else:
            best_san = board.san(best_move) if best_move in board.legal_moves else best
            console.print(f"[bold red]✗  The move was [bold]{best_san}[/][/]")
            db.record_answer(idx, False); incorrect+=1
        total = correct+incorrect
        console.print(f"  [green]{correct}✓[/]/[red]{incorrect}✗[/]  "
                      f"Acc: {100*correct//total}%\n")
    console.print(Rule())
    console.print(f"[bold green]Review complete![/]  {correct} correct / {incorrect} incorrect.")

# ══════════════════════════════════════════════════════════════════════
# 7. MY PUZZLES
# ══════════════════════════════════════════════════════════════════════

def run_my_puzzles():
    console.print(Rule("[bold green]My Puzzles[/]"))
    from features import MistakeDB
    db = MistakeDB()
    if not db.items:
        console.print("[yellow]No mistakes recorded yet.[/]  Play games to build your bank."); return
    quality_filter = Prompt.ask("Filter [blunder/mistake/all]", default="blunder")
    if quality_filter=="blunder":    pool = [m for m in db.items if m.get("quality")=="blunder"]
    elif quality_filter=="mistake":  pool = [m for m in db.items if m.get("quality") in ("blunder","mistake")]
    else:                            pool = list(db.items)
    if not pool: console.print("[yellow]No positions match.[/]"); return
    random.shuffle(pool); correct=total=0
    for item in pool:
        try: board = chess.Board(item["fen"])
        except Exception: continue
        side = "White" if board.turn==chess.WHITE else "Black"
        console.print(Panel(f"{side} to move — find the best move\n"
                            f"[dim]You played: {item.get('move','?')}  |  "
                            f"Quality: {item.get('quality','?')}[/]", border_style="yellow"))
        console.print(render_board(board))
        best = item.get("best","")
        try: best_move = chess.Move.from_uci(best)
        except Exception: continue
        user = Prompt.ask("  Your move").strip(); total+=1
        try:
            played = board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
        except Exception:
            console.print("[red]Invalid.[/]"); continue
        if played==best_move:
            console.print("[bold green]✓ Correct![/]"); correct+=1
        else:
            best_san = board.san(best_move) if best_move in board.legal_moves else best
            console.print(f"[bold red]✗  Best: [bold]{best_san}[/][/]")
        acc = f"{100*correct//total}%" if total else "—"
        console.print(f"  [green]{correct}✓[/]/[red]{total-correct}✗[/]  Acc {acc}\n")
        if not Confirm.ask("Next?", default=True): break

# ══════════════════════════════════════════════════════════════════════
# 8. OPENING DRILL
# ══════════════════════════════════════════════════════════════════════

def run_drill():
    console.print(Rule("[bold green]Opening Drill[/]"))
    from opening_trainer import OpeningTrainer
    colour_str = Prompt.ask("Your colour [white/black]", choices=["white","black"], default="white")
    rounds     = IntPrompt.ask("Rounds", default=10)
    rep        = Prompt.ask("Repertoire PGN (Enter for built-in)", default="")
    colour     = chess.WHITE if colour_str=="white" else chess.BLACK
    trainer    = OpeningTrainer(colour=colour)
    if rep: trainer.load_pgn_repertoire(rep)
    correct = incorrect = 0
    for rnd in range(1, rounds+1):
        line  = random.choice(trainer.lines)
        board = chess.Board(); last = None
        console.print(Panel(f"[bold]{line.name}[/]  [dim][{line.eco}][/]\n"
                            f"You are [bold]{'White' if colour==chess.WHITE else 'Black'}[/]",
                            title=f"Round {rnd}/{rounds}", border_style="cyan"))
        ok = True
        for i, uci in enumerate(line.moves):
            move = chess.Move.from_uci(uci)
            if board.turn==colour:
                console.print(render_board(board, last))
                user = Prompt.ask(f"  {board.fullmove_number}{'.' if colour==chess.WHITE else '…'} Your move").strip()
                try:
                    played = board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
                except Exception:
                    console.print("[red]Invalid.[/]"); ok=False; incorrect+=1; break
                if played==move:
                    console.print(f"[green]✓ ({board.san(move)})[/]"); correct+=1
                else:
                    exp = board.san(move)
                    got = board.san(played) if played in board.legal_moves else user
                    console.print(f"[red]✗ Expected [bold]{exp}[/], played [bold]{got}[/][/]")
                    incorrect+=1; ok=False; break
            else:
                console.print(f"  [dim]Opponent:[/] [white]{board.san(move)}[/]")
            last=move; board.push(move)
        if ok: console.print("[bold green]✓ Line complete![/]")
        total = correct+incorrect
        acc   = 100*correct/total if total else 0
        console.print(f"  [green]{correct}✓[/]/[red]{incorrect}✗[/]  Acc [bold]{acc:.0f}%[/]\n")
    console.print(Rule("[green]Drill Complete[/]"))
    total = correct+incorrect
    console.print(f"Final: [bold green]{100*correct/(total+1e-9):.1f}%[/]  "
                  f"[green]{correct}✓[/]/[red]{incorrect}✗[/]")

# ══════════════════════════════════════════════════════════════════════
# 9. GAME ANALYSIS
# ══════════════════════════════════════════════════════════════════════

def run_analyse():
    console.print(Rule("[bold green]Game Analyser[/]"))
    pgn_path = Prompt.ask("[cyan]PGN file path[/]")
    depth    = IntPrompt.ask("[cyan]Depth[/]", default=18)
    try:
        text = Path(pgn_path).read_text()
    except FileNotFoundError:
        console.print(f"[red]File not found: {pgn_path}[/]"); return
    game = chess.pgn.read_game(io.StringIO(text))
    if not game: console.print("[red]Could not parse PGN.[/]"); return
    white = game.headers.get("White","?"); black = game.headers.get("Black","?")
    console.print(Panel(f"[bold]{white}[/] vs [bold]{black}[/]", border_style="yellow"))
    from engine import StockfishEngine, extract_features
    from classifier import annotate_game, summarise
    annotations = []; total_moves = sum(1 for _ in game.mainline_moves())
    with Progress(SpinnerColumn(), TextColumn("{task.description}"),
                  BarColumn(), TextColumn("{task.percentage:>3.0f}%"),
                  TimeElapsedColumn(), console=console) as progress:
        task = progress.add_task("[cyan]Analysing…", total=total_moves)
        with StockfishEngine(path=sf_path()) as eng:
            board = game.board(); node = game
            while node.variations:
                next_node = node.variations[0]; move = next_node.move
                from classifier import AnnotatedMove, _cpl, classify_move
                ev_b  = eng.analyse(board, depth=depth)[0]
                feats = extract_features(board)
                colour= board.turn; mn=board.fullmove_number
                san   = board.san(move); uci=move.uci()
                board.push(move)
                ev_a  = eng.analyse(board, depth=depth)[0]
                cpl   = _cpl(ev_b, ev_a, colour)
                missed= ev_b.mate_in is not None and ev_b.mate_in>0 and ev_a.mate_in is None
                is_bm = missed or (cpl>200 and ev_a.mate_in is not None and ev_a.mate_in<0)
                quality = classify_move(cpl, is_bm)
                annotations.append(AnnotatedMove(
                    move_number=mn, colour="white" if colour==chess.WHITE else "black",
                    move_uci=uci, move_san=san, eval_before=ev_b, eval_after=ev_a,
                    quality=quality, centipawn_loss=max(0.0,cpl), features=feats))
                node=next_node
                progress.update(task, advance=1,
                                description=f"[cyan]{mn}{'.' if colour==chess.WHITE else '…'}{san}")
    tbl = Table(title="Move Annotations", box=box.SIMPLE_HEAVY, show_lines=False)
    tbl.add_column("#",    style="dim",       width=5)
    tbl.add_column("Move", style="bold white", width=8)
    tbl.add_column("Quality",                  width=12)
    tbl.add_column("CPL",  justify="right",    width=6)
    tbl.add_column("Eval", justify="right",    width=8)
    for ann in annotations:
        q   = ann.quality.value; sty=QUALITY_STYLE.get(q,"white"); icon=QUALITY_ICON.get(q,"")
        num = f"{ann.move_number}{'.' if ann.colour=='white' else '…'}"
        tbl.add_row(num, ann.move_san, Text(f"{icon} {q}",style=sty),
                    f"{ann.centipawn_loss:.0f}" if ann.centipawn_loss>0 else "-",
                    f"{ann.eval_after.score_float:+.2f}")
    console.print(tbl)
    summary = summarise(annotations)
    for side in ("white","black"):
        s = summary.get(side,{})
        if not s: continue
        fg = "bold white" if side=="white" else "bold grey50"
        grid = Table.grid(padding=(0,2)); grid.add_column(); grid.add_column()
        grid.add_row("Accuracy", f"[bold green]{s['accuracy_pct']}%[/]")
        grid.add_row("Avg CPL",  str(s["avg_cpl"]))
        for qname,cnt in s["counts"].items():
            if cnt:
                sty2=QUALITY_STYLE.get(qname,"white"); icon2=QUALITY_ICON.get(qname,"")
                grid.add_row(f"[{sty2}]{icon2} {qname}[/]",f"[{sty2}]{cnt}[/]")
        console.print(Panel(grid, title=f"[{fg}]{side.upper()}[/]", border_style="white", width=36))

# ══════════════════════════════════════════════════════════════════════
# 10. OPENING EXPLORER
# ══════════════════════════════════════════════════════════════════════

def run_opening_explorer():
    console.print(Rule("[bold green]Opening Explorer[/]"))
    console.print("[dim]Enter moves to explore. 'undo' · 'quit'[/]\n")
    import urllib.request, urllib.parse
    board = chess.Board()
    while True:
        console.print(render_board(board))
        try:
            params = urllib.parse.urlencode({"fen":board.fen(),"moves":10,"topGames":0,"recentGames":0})
            req = urllib.request.Request(
                f"https://explorer.lichess.ovh/lichess?{params}",
                headers={"User-Agent":"ChessTrainingSystem/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
            w=data.get("white",0); d=data.get("draws",0); b2=data.get("black",0)
            total=w+d+b2
            if total>0:
                op_name = data.get("opening",{}).get("name","") if data.get("opening") else ""
                if op_name: console.print(f"  [bold cyan]{op_name}[/]")
                bw=int(30*w/total); bd=int(30*d/total); bb=30-bw-bd
                console.print(
                    f"  [white on grey85]{'█'*bw}[/][grey50 on grey50]{'█'*bd}[/][black on grey20]{'█'*bb}[/]"
                    f"  [white]W {100*w//total}%[/] [dim]D {100*d//total}%[/] [grey50]B {100*b2//total}%[/]"
                    f"  [dim]{total:,} games[/]")
                tbl = Table(box=box.SIMPLE, padding=(0,1))
                tbl.add_column("Move",   style="bold white", width=7)
                tbl.add_column("Games",  justify="right",    width=9)
                tbl.add_column("W%",     justify="right",    width=6)
                tbl.add_column("D%",     justify="right",    width=6)
                tbl.add_column("B%",     justify="right",    width=6)
                for mv in data.get("moves",[]):
                    san=mv.get("san","?"); g=mv["white"]+mv["draws"]+mv["black"]
                    if g==0: continue
                    tbl.add_row(san,f"{g:,}",f"{100*mv['white']//g}%",
                                f"{100*mv['draws']//g}%",f"{100*mv['black']//g}%")
                console.print(tbl)
            else:
                console.print("  [dim]No data for this position.[/]")
        except Exception as e:
            console.print(f"  [yellow]Explorer error: {e}[/]")
        turn = "White" if board.turn==chess.WHITE else "Black"
        user = Prompt.ask(f"  {turn} to move (or 'undo'/'quit')").strip()
        if user.lower()=="quit": break
        elif user.lower()=="undo":
            if board.move_stack: board.pop()
        elif user:
            try:
                mv = board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
                if mv in board.legal_moves: board.push(mv)
                else: console.print("[red]Illegal.[/]")
            except Exception: console.print("[red]Invalid.[/]")

# ══════════════════════════════════════════════════════════════════════
# 11. TABLEBASE
# ══════════════════════════════════════════════════════════════════════

def run_tablebase():
    console.print(Rule("[bold green]Tablebase Lookup[/]"))
    fen_input = Prompt.ask("[cyan]FEN (Enter for test position)[/]",
                           default="8/8/8/8/8/8/6K1/4k3 w - - 0 1")
    try: board = chess.Board(fen_input)
    except Exception: console.print("[red]Invalid FEN.[/]"); return
    import urllib.request, urllib.parse
    CAT_STYLE={"win":"bold green","loss":"bold red","draw":"bold yellow",
               "cursed-win":"yellow","blessed-loss":"yellow"}
    LABELS={"win":"White wins","loss":"Black wins","draw":"Draw",
            "cursed-win":"Cursed Win","blessed-loss":"Blessed Loss"}
    while True:
        pc = len(board.piece_map()); console.print(render_board(board))
        console.print(f"  [dim]{pc} pieces[/]")
        if pc>7:
            console.print("[yellow]Too many pieces (need ≤7).[/]")
            user=Prompt.ask("  Move or 'quit'").strip()
            if user.lower()=="quit": break
            try:
                mv=board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
                if mv in board.legal_moves: board.push(mv)
            except Exception: pass
            continue
        try:
            params=urllib.parse.urlencode({"fen":board.fen()})
            req=urllib.request.Request(f"https://tablebase.lichess.ovh/standard?{params}",
                                        headers={"User-Agent":"ChessTrainingSystem/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data=json.loads(resp.read().decode())
            cat=data.get("category","unknown"); dtz=data.get("dtz"); dtm=data.get("dtm")
            sty=CAT_STYLE.get(cat,"white"); label=LABELS.get(cat,cat)
            parts=[f"[{sty}]{label}[/]"]
            if dtz is not None: parts.append(f"[dim]DTZ {dtz}[/]")
            if dtm is not None: parts.append(f"[dim]Mate in {abs(dtm)//2+abs(dtm)%2}[/]")
            console.print("  "+"  ·  ".join(parts))
            tbl=Table(box=box.SIMPLE,padding=(0,1))
            tbl.add_column("Move",style="bold white",width=7)
            tbl.add_column("Result",width=14)
            tbl.add_column("DTZ",justify="right",width=6)
            for mv in data.get("moves",[])[:8]:
                san=mv.get("san","?"); mcat=mv.get("category","?"); mdtz=mv.get("dtz","")
                msty=CAT_STYLE.get(mcat,"white"); mlbl=LABELS.get(mcat,mcat)
                tbl.add_row(san, Text(mlbl,style=msty), str(mdtz))
            console.print(tbl)
        except Exception as e:
            console.print(f"  [yellow]Tablebase error: {e}[/]")
        user=Prompt.ask("  Move (or 'undo'/'quit')").strip()
        if user.lower()=="quit": break
        elif user.lower()=="undo":
            if board.move_stack: board.pop()
        else:
            try:
                mv=board.parse_san(user) if len(user)<5 else chess.Move.from_uci(user)
                if mv in board.legal_moves: board.push(mv)
                else: console.print("[red]Illegal.[/]")
            except Exception: console.print("[red]Invalid.[/]")

# ══════════════════════════════════════════════════════════════════════
# 12. BLUNDER PREDICT
# ══════════════════════════════════════════════════════════════════════

def run_predict():
    console.print(Rule("[bold green]Blunder Risk Predictor[/]"))
    fen   = Prompt.ask("[cyan]FEN[/]")
    model = Prompt.ask("[cyan]Model path[/]", default="blunder_model.pt")
    try: board = chess.Board(fen)
    except Exception: console.print("[red]Invalid FEN.[/]"); return
    try:
        from blunder_model import BlunderPredictor
        predictor = BlunderPredictor(); predictor.load(model)
        prob = predictor.predict(board)
    except Exception as e:
        console.print(f"[red]Model error: {e}[/]"); return
    console.print(render_board(board))
    pct    = int(prob*100); colour="red" if prob>0.6 else "yellow" if prob>0.35 else "green"
    filled = int(prob*30)
    bar    = f"[{colour}]{'█'*filled}[/][dim]{'░'*(30-filled)}[/]"
    verdict= ("⚠  High blunder risk" if prob>0.6
              else "⚡ Moderate complexity" if prob>0.35
              else "✓  Manageable")
    grid=Table.grid(padding=(0,2)); grid.add_column(); grid.add_column()
    grid.add_row("Risk",   f"{bar}  [{colour}]{pct}%[/]")
    grid.add_row("Verdict",f"[{colour}]{verdict}[/]")
    console.print(Panel(grid, border_style=colour))

# ══════════════════════════════════════════════════════════════════════
# SHARED GAME NAVIGATOR
# ══════════════════════════════════════════════════════════════════════

def _navigate_game(game, title=""):
    nodes=[game]; node=game
    while node.variations: node=node.variations[0]; nodes.append(node)
    pos=0
    console.print(f"[dim]← back · → next · analyse · quit[/]\n")
    while True:
        b=game.board()
        for n in nodes[1:pos+1]: b.push(n.move)
        lm=nodes[pos].move if pos>0 else None
        console.print(render_board(b,lm))
        console.print(f"  [dim]Move {pos}/{len(nodes)-1}[/]"
                      +(f"  [bold cyan]{title}[/]" if title else ""))
        user=Prompt.ask("  [back/b / next/n / analyse / quit]").strip().lower()
        if user in ("back","b","<","left") and pos>0: pos-=1
        elif user in ("next","n",">","right") and pos<len(nodes)-1: pos+=1
        elif user=="analyse":
            depth=IntPrompt.ask("Depth",default=16)
            console.print("[cyan]Analysing…[/]")
            try:
                from engine import StockfishEngine
                from classifier import annotate_game, summarise
                with StockfishEngine(path=sf_path()) as eng:
                    anns=annotate_game(game,eng,depth=depth)
                s=summarise(anns)
                for side in ("white","black"):
                    ss=s.get(side,{})
                    if ss:
                        fg="bold white" if side=="white" else "bold grey50"
                        console.print(f"  [{fg}]{side.upper()}[/]  "
                                      f"Accuracy [green]{ss['accuracy_pct']}%[/]  "
                                      f"Avg CPL [yellow]{ss['avg_cpl']}[/]")
            except Exception as e: console.print(f"[red]Error: {e}[/]")
        elif user=="quit": break

# ══════════════════════════════════════════════════════════════════════
# 13. LICHESS GAMES
# ══════════════════════════════════════════════════════════════════════

def run_lichess_games():
    console.print(Rule("[bold green]Lichess Game Importer[/]"))
    username=Prompt.ask("[cyan]Lichess username[/]",default=CFG.get("lichess_username",""))
    if not username: return
    CFG["lichess_username"]=username; save_cfg(CFG)
    count=IntPrompt.ask("Number of games",default=20)
    console.print(f"[cyan]Downloading {count} games for {username}…[/]")
    try:
        import urllib.request
        url=f"https://lichess.org/api/games/user/{username}?max={count}&opening=true&pgnInJson=false"
        req=urllib.request.Request(url,headers={"Accept":"application/x-ndjson",
                                                  "User-Agent":"ChessTrainingSystem/1.0"})
        with urllib.request.urlopen(req,timeout=20) as resp:
            raw=resp.read().decode()
        games=[]
        for line in raw.strip().splitlines():
            if line.strip():
                try: games.append(json.loads(line))
                except Exception: pass
        console.print(f"[green]{len(games)} games downloaded.[/]\n")
    except Exception as e:
        console.print(f"[red]Error: {e}[/]"); return
    tbl=Table(box=box.SIMPLE,padding=(0,1))
    tbl.add_column("#",style="dim",width=4)
    tbl.add_column("White",width=16); tbl.add_column("Black",width=16)
    tbl.add_column("Result",justify="center",width=7)
    tbl.add_column("Opening",width=24)
    for i,g in enumerate(games[:20],1):
        players=g.get("players",{}); w=players.get("white",{}).get("user",{}).get("name","?")
        b2=players.get("black",{}).get("user",{}).get("name","?")
        winner=g.get("winner","draw")
        result="1-0" if winner=="white" else "0-1" if winner=="black" else "½-½"
        opening=g.get("opening",{}).get("name","?")[:22] if g.get("opening") else "?"
        tbl.add_row(str(i),w,b2,result,opening)
    console.print(tbl)
    idx=IntPrompt.ask("Select game #",default=1)-1
    if idx<0 or idx>=len(games): return
    pgn_text=games[idx].get("pgn","")
    if not pgn_text: console.print("[yellow]No PGN available.[/]"); return
    game=chess.pgn.read_game(io.StringIO(pgn_text))
    if game: _navigate_game(game)

# ══════════════════════════════════════════════════════════════════════
# 14. CHESS.COM GAMES
# ══════════════════════════════════════════════════════════════════════

def run_chesscom_games():
    console.print(Rule("[bold green]Chess.com Game Importer[/]"))
    username=Prompt.ask("[cyan]Chess.com username[/]",default=CFG.get("chesscom_username",""))
    if not username: return
    CFG["chesscom_username"]=username; save_cfg(CFG)
    import datetime
    now=datetime.datetime.now()
    month=Prompt.ask("Month [YYYY/MM]",default=now.strftime("%Y/%m"))
    console.print(f"[cyan]Downloading {month} games for {username}…[/]")
    try:
        import urllib.request
        url=f"https://api.chess.com/pub/player/{username}/games/{month}"
        req=urllib.request.Request(url,headers={"User-Agent":"ChessTrainingSystem/1.0"})
        with urllib.request.urlopen(req,timeout=15) as resp:
            data=json.loads(resp.read().decode())
        games=data.get("games",[])
        console.print(f"[green]{len(games)} games downloaded.[/]\n")
    except Exception as e:
        console.print(f"[red]Error: {e}[/]"); return
    tbl=Table(box=box.SIMPLE,padding=(0,1))
    tbl.add_column("#",style="dim",width=4)
    tbl.add_column("White",width=16); tbl.add_column("Black",width=16)
    tbl.add_column("Result",justify="center",width=7)
    for i,g in enumerate(games[:20],1):
        w=g.get("white",{}).get("username","?"); b2=g.get("black",{}).get("username","?")
        wres=g.get("white",{}).get("result","")
        result="1-0" if wres=="win" else "0-1" if wres in ("checkmated","resigned","timeout","abandoned") else "½-½"
        tbl.add_row(str(i),w,b2,result)
    console.print(tbl)
    idx=IntPrompt.ask("Select game #",default=1)-1
    if idx<0 or idx>=len(games): return
    pgn_text=games[idx].get("pgn","")
    if not pgn_text: console.print("[yellow]No PGN available.[/]"); return
    game=chess.pgn.read_game(io.StringIO(pgn_text))
    if game: _navigate_game(game)

# ══════════════════════════════════════════════════════════════════════
# 15. FAMOUS GAMES
# ══════════════════════════════════════════════════════════════════════

def run_famous_games():
    console.print(Rule("[bold green]Famous Games Database[/]"))
    from features import FAMOUS_GAMES
    tbl=Table(box=box.SIMPLE,padding=(0,1))
    tbl.add_column("#",style="dim",width=4)
    tbl.add_column("White",width=16); tbl.add_column("Black",width=16)
    tbl.add_column("Year",justify="right",width=6)
    tbl.add_column("Opening",width=24)
    for i,g in enumerate(FAMOUS_GAMES,1):
        tbl.add_row(str(i),g["white"],g["black"],str(g["year"]),g["opening"])
    console.print(tbl)
    idx=IntPrompt.ask("Select game #",default=1)-1
    if idx<0 or idx>=len(FAMOUS_GAMES): return
    g=FAMOUS_GAMES[idx]
    game=chess.pgn.read_game(io.StringIO(g["pgn"]))
    if not game: return
    console.print(Panel(
        f"[bold]{g['white']}[/] vs [bold]{g['black']}[/]  {g['year']}\n"
        f"[dim]{g['event']}[/]\n\n[italic]{g.get('notes','')}[/]",
        border_style="cyan"))
    _navigate_game(game, title=f"{g['white']} vs {g['black']}")

# ══════════════════════════════════════════════════════════════════════
# 16. REPERTOIRE
# ══════════════════════════════════════════════════════════════════════

def run_repertoire():
    console.print(Rule("[bold green]Repertoire Manager[/]"))
    from features import RepertoireDB
    db=RepertoireDB()
    if not db.lines:
        console.print("[yellow]No lines saved yet.[/]  Record lines in the desktop app."); return
    tbl=Table(box=box.SIMPLE,padding=(0,1))
    tbl.add_column("#",style="dim",width=4)
    tbl.add_column("Name",width=24); tbl.add_column("Colour",width=8)
    tbl.add_column("Moves",justify="right",width=7)
    tbl.add_column("Notes",style="dim",width=30)
    for i,l in enumerate(db.lines,1):
        tbl.add_row(str(i),l["name"],l.get("colour","?"),
                    str(len(l.get("moves",[]))),l.get("notes","")[:28])
    console.print(tbl)
    idx=IntPrompt.ask("Select line (0 to exit)",default=0)-1
    if idx<0: return
    if idx>=len(db.lines): return
    line=db.lines[idx]; board=chess.Board(); tokens=[]
    for i,uci in enumerate(line["moves"]):
        mv=chess.Move.from_uci(uci)
        if i%2==0: tokens.append(f"{board.fullmove_number}.")
        tokens.append(board.san(mv)); board.push(mv)
    console.print(Panel(f"[bold]{line['name']}[/]  [dim]{line.get('colour','')}[/]\n\n"
                        f"{' '.join(tokens)}\n\n[italic]{line.get('notes','')}[/]",
                        border_style="cyan"))
    console.print(render_board(board))
    if Confirm.ask("Export as PGN?", default=False):
        pgn=db.to_pgn(idx)
        out=Prompt.ask("Save path",default=f"{line['name'].replace(' ','_')}.pgn")
        Path(out).write_text(pgn)
        console.print(f"[green]Saved to {out}[/]")

# ══════════════════════════════════════════════════════════════════════
# 17. PLAYER PROFILE
# ══════════════════════════════════════════════════════════════════════

def run_profile():
    console.print(Rule("[bold green]Player Profile[/]"))
    from features import PlayerProfile, MistakeDB
    profile=PlayerProfile(); s=profile.stats.summary()
    if not s:
        console.print("[yellow]No games recorded yet.[/]"); return
    rating=profile.estimated_rating()
    trend=s.get("trend",0); tc="green" if trend>=0 else "red"
    grid=Table.grid(padding=(0,2)); grid.add_column(width=22); grid.add_column()
    grid.add_row("Estimated rating",  f"[bold cyan]{rating}[/]")
    grid.add_row("Games played",       str(s["games"]))
    grid.add_row("W / D / L",         f"[green]{s['wins']}[/] / {s['draws']} / [red]{s['losses']}[/]")
    grid.add_row("Win rate",          f"[green]{s['win_rate']}%[/]")
    grid.add_row("Avg accuracy",      f"[bold green]{s['avg_accuracy']}%[/]")
    grid.add_row("Avg CPL",           f"[yellow]{s['avg_cpl']}[/]")
    grid.add_row("Avg blunders/game", f"[red]{s['avg_blunders']}[/]")
    grid.add_row("Best accuracy",     f"[cyan]{s['best_accuracy']}%[/]")
    grid.add_row("Accuracy trend",    f"[{tc}]{'+' if trend>=0 else ''}{trend:.1f}%[/]")
    console.print(Panel(grid, title="Performance", border_style="cyan"))
    openings=profile.strongest_openings()
    og=Table.grid(padding=(0,2)); og.add_column()
    for o in openings: og.add_row(f"  [dim]·[/]  {o}")
    console.print(Panel(og, title="Most Played Openings", border_style="blue"))
    findings=profile.weakness_report()
    wg=Table.grid(padding=(0,2)); wg.add_column()
    for f in findings: wg.add_row(f"  [dim]▸[/]  {f}")
    console.print(Panel(wg, title="Coach's Assessment", border_style="yellow"))
    mdb=MistakeDB()
    console.print(f"\n  SRS: [cyan]{mdb.due_count()}[/] due today / [dim]{mdb.total()} total[/]")

# ══════════════════════════════════════════════════════════════════════
# 18. STATS
# ══════════════════════════════════════════════════════════════════════

def run_stats():
    console.print(Rule("[bold green]Statistics[/]"))
    from features import StatsDB
    db=StatsDB.load(); s=db.summary()
    if not s: console.print("[yellow]No games yet.[/]"); return
    accs=s.get("recent_accuracies",[])
    if accs:
        MAX_H=6; bars=[]
        for a in accs[-40:]:
            h=max(1,round(a/100*MAX_H)); col="green" if a>=80 else "yellow" if a>=60 else "red"
            bars.append(f"[{col}]{'█'*h}{'░'*(MAX_H-h)}[/]")
        sparkline="  ".join(bars)
        console.print(Panel(f"  {sparkline}\n  [dim]Last {len(accs)} games[/]",
                            title="Accuracy History", border_style="cyan"))
    grid=Table.grid(padding=(0,3)); grid.add_column(width=20); grid.add_column()
    grid.add_row("Games",        str(s["games"]))
    grid.add_row("Avg accuracy", f"[bold green]{s['avg_accuracy']}%[/]")
    grid.add_row("Avg CPL",      f"[yellow]{s['avg_cpl']}[/]")
    grid.add_row("Avg blunders", f"[red]{s['avg_blunders']}[/]")
    grid.add_row("Win rate",     f"[green]{s['win_rate']}%[/]")
    grid.add_row("W / D / L",   f"{s['wins']} / {s['draws']} / {s['losses']}")
    grid.add_row("Best accuracy",f"[cyan]{s['best_accuracy']}%[/]")
    trend=s.get("trend",0)
    grid.add_row("5-game trend", f"[{'green' if trend>=0 else 'red'}]{'+' if trend>=0 else ''}{trend:.1f}%[/]")
    console.print(Panel(grid, title="Statistics", border_style="blue"))
    if db.games:
        tbl=Table(title="Recent Games",box=box.SIMPLE,padding=(0,1))
        tbl.add_column("Date",style="dim",width=12)
        tbl.add_column("Acc%",justify="right",width=6)
        tbl.add_column("CPL",justify="right",width=6)
        tbl.add_column("Blunders",justify="right",width=9)
        tbl.add_column("Result",width=8); tbl.add_column("Opening",style="dim",width=26)
        for g in db.games[-5:][::-1]:
            rs="green" if g["result"]=="win" else "red" if g["result"]=="loss" else "yellow"
            tbl.add_row(g.get("date","?"),f"{g['accuracy']:.1f}",str(g["avg_cpl"]),
                        str(g["blunders"]),Text(g["result"],style=rs),g.get("opening","")[:24])
        console.print(tbl)

# ══════════════════════════════════════════════════════════════════════
# 19. TRAIN MODEL
# ══════════════════════════════════════════════════════════════════════

def run_train():
    console.print(Rule("[bold green]Train Blunder Model[/]"))
    pgn       = Prompt.ask("[cyan]PGN database path[/]")
    max_games = IntPrompt.ask("[cyan]Max games[/]", default=500)
    epochs    = IntPrompt.ask("[cyan]Epochs[/]", default=50)
    out       = Prompt.ask("[cyan]Output path[/]", default="blunder_model.pt")
    from engine import StockfishEngine
    from classifier import annotate_game
    from blunder_model import BlunderPredictor, build_dataset
    try: text = Path(pgn).read_text()
    except FileNotFoundError:
        console.print(f"[red]File not found: {pgn}[/]"); return
    pgn_io=io.StringIO(text); all_ann=[]; gc=0
    with Progress(SpinnerColumn(),TextColumn("{task.description}"),BarColumn(),
                  TextColumn("{task.completed}/{task.total}"),console=console) as progress:
        task=progress.add_task("[cyan]Annotating…",total=max_games)
        with StockfishEngine(path=sf_path()) as engine:
            while gc<max_games:
                game=chess.pgn.read_game(pgn_io)
                if game is None: break
                try: all_ann.append(annotate_game(game,engine,depth=14))
                except Exception as e: console.print(f"[yellow]⚠ {e}[/]")
                gc+=1; progress.update(task,advance=1)
    import numpy as np
    X,y=build_dataset(all_ann)
    console.print(f"Dataset: [bold]{len(X)}[/]  blunders: [red]{int(y.sum())}[/]")
    predictor=BlunderPredictor()
    with Progress(SpinnerColumn(),TextColumn("{task.description}"),BarColumn(),
                  TextColumn("epoch {task.completed}/{task.total}"),console=console) as progress:
        task=progress.add_task("[cyan]Training…",total=epochs)
        orig_fit=predictor.fit
        def fit_p(*a,**kw):
            kw["verbose"]=False; result=orig_fit(*a,**kw)
            for tl,vl,auc in zip(result["train_loss"],result["val_loss"],result["val_auc"]):
                progress.update(task,advance=1,
                                description=f"[cyan]Training…  loss={tl:.4f}  AUC={auc:.4f}")
            return result
        history=fit_p(X,y,epochs=epochs)
    predictor.save(out)
    console.print(Panel(f"Final AUC: [bold green]{history['val_auc'][-1]:.4f}[/]\n"
                        f"Saved: [cyan]{out}[/]",title="Done",border_style="green"))

# ══════════════════════════════════════════════════════════════════════
# DISPATCH + MAIN
# ══════════════════════════════════════════════════════════════════════

DISPATCH = {
    "1":run_play,"2":run_coach,"3":run_puzzles,"4":run_lichess_puzzles,
    "5":run_endgame,"6":run_spaced_repetition,"7":run_my_puzzles,"8":run_drill,
    "9":run_analyse,"10":run_opening_explorer,"11":run_tablebase,"12":run_predict,
    "13":run_lichess_games,"14":run_chesscom_games,"15":run_famous_games,
    "16":run_repertoire,"17":run_profile,"18":run_stats,"19":run_train,
}

def show_shortcuts():
    tbl=Table(box=box.SIMPLE_HEAVY,padding=(0,2))
    tbl.add_column("Command",    style="bold cyan",width=14)
    tbl.add_column("Where",      style="dim",      width=22)
    tbl.add_column("Effect",     style="white",    width=40)
    for row in [
        ("hint",        "Play / Coach",       "Best move from Stockfish"),
        ("eval",        "Play / Coach",       "Evaluation bar + best move"),
        ("undo",        "Play / Coach",       "Take back last two half-moves"),
        ("difficulty",  "Play",               "Change difficulty mid-game"),
        ("flip",        "Play",               "Flip the board"),
        ("blindfold",   "Play",               "Hide / show pieces"),
        ("hint",        "Puzzles / Endgame",  "Show hint for this position"),
        ("solution",    "Endgame",            "Reveal full solution line"),
        ("skip",        "Puzzles",            "Skip to next puzzle"),
        ("back / next", "Game navigation",    "Step through moves"),
        ("analyse",     "Lichess / Chess.com","Run Stockfish on selected game"),
        ("undo",        "Explorer / Tablebase","Undo last move"),
        ("quit",        "Anywhere",           "Return to main menu"),
    ]: tbl.add_row(*row)
    console.print(Panel(tbl, title="[bold]Command Reference[/]",
                        border_style="cyan", box=box.ROUNDED))

def main():
    show_shortcuts()
    Prompt.ask("\n[dim]Press Enter to start[/]", default="")
    while True:
        show_banner()
        choice = main_menu()
        if choice == "0":
            console.print("\n[bold green]Goodbye! ♟[/]\n"); break
        fn = DISPATCH.get(choice)
        if fn:
            try:
                fn()
            except KeyboardInterrupt:
                console.print("\n[yellow]Interrupted.[/]")
            except Exception as e:
                console.print(f"\n[red]Error: {e}[/]")
                import traceback; console.print(f"[dim]{traceback.format_exc()}[/]")
        Prompt.ask("\n[dim]Press Enter to return to menu[/]", default="")

if __name__ == "__main__":
    main()
