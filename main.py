"""
main.py — Chess Engine + Training System
=========================================

CLI entry-point that wires all four components together.

Usage examples
--------------
# Analyse a PGN file and get a full annotated report
python main.py analyse --pgn my_game.pgn --depth 20

# Start an interactive opening drill
python main.py drill --colour white --rounds 15

# Train the blunder model on a PGN database
python main.py train --pgn database.pgn --epochs 50 --out blunder_model.pt

# Predict blunder probability for a single FEN
python main.py predict --fen "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1" \
                       --model blunder_model.pt

# Live best-move suggestion (interactive)
python main.py play
"""

import argparse
import sys
import chess
import chess.pgn
import io
import json
from pathlib import Path


# ------------------------------------------------------------------ #
#  Command: analyse                                                   #
# ------------------------------------------------------------------ #

def cmd_analyse(args):
    from engine import StockfishEngine
    from classifier import annotate_game, summarise

    pgn_text = Path(args.pgn).read_text()
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        print("ERROR: Could not parse PGN.", file=sys.stderr)
        sys.exit(1)

    print(f"\nAnalysing: {game.headers.get('White','?')} vs "
          f"{game.headers.get('Black','?')}  [{game.headers.get('Event','?')}]")
    print(f"Depth: {args.depth}\n")

    with StockfishEngine(threads=args.threads) as engine:
        annotations = annotate_game(game, engine, depth=args.depth)

    # Print move-by-move
    for ann in annotations:
        q_label = ann.quality.value.upper()[:3]
        print(
            f"  {ann.move_number}{'.' if ann.colour=='white' else '...'}"
            f"{ann.move_san:<8} [{q_label}]  "
            f"cpl={ann.centipawn_loss:>5.1f}  "
            f"eval={ann.eval_after.score_float:+.2f}"
        )

    summary = summarise(annotations)
    print("\n" + "="*55)
    for side in ("white", "black"):
        s = summary.get(side, {})
        if not s:
            continue
        print(f"\n  {side.upper()}")
        print(f"    Accuracy : {s['accuracy_pct']}%")
        print(f"    Avg CPL  : {s['avg_cpl']}")
        print(f"    Moves    : {s['moves']}")
        for qname, cnt in s['counts'].items():
            if cnt:
                print(f"    {qname:<12}: {cnt}")

    if args.json:
        out = {"summary": summary,
               "moves": [{"san": a.move_san, "quality": a.quality.value,
                          "cpl": a.centipawn_loss} for a in annotations]}
        print("\n" + json.dumps(out, indent=2))


# ------------------------------------------------------------------ #
#  Command: drill                                                     #
# ------------------------------------------------------------------ #

def cmd_drill(args):
    from opening_trainer import OpeningTrainer
    colour = chess.WHITE if args.colour.lower() == "white" else chess.BLACK
    trainer = OpeningTrainer(colour=colour)
    if args.repertoire:
        trainer.load_pgn_repertoire(args.repertoire)
    trainer.start_drill(n_rounds=args.rounds)


# ------------------------------------------------------------------ #
#  Command: train                                                     #
# ------------------------------------------------------------------ #

def cmd_train(args):
    from engine import StockfishEngine
    from classifier import annotate_game
    from blunder_model import BlunderPredictor, build_dataset
    import numpy as np

    pgn_text = Path(args.pgn).read_text()
    pgn_io = io.StringIO(pgn_text)

    all_annotations = []
    game_count = 0
    print(f"Loading games from {args.pgn} …")

    with StockfishEngine(threads=args.threads) as engine:
        while True:
            game = chess.pgn.read_game(pgn_io)
            if game is None or game_count >= args.max_games:
                break
            print(f"  Annotating game {game_count+1} …", end="\r")
            try:
                ann = annotate_game(game, engine, depth=args.depth)
                all_annotations.append(ann)
            except Exception as e:
                print(f"\n  ⚠  Skipped game {game_count+1}: {e}")
            game_count += 1

    print(f"\nAnnotated {game_count} games.")
    X, y = build_dataset(all_annotations)
    print(f"Dataset: {len(X)} positions  "
          f"(blunders: {int(y.sum())}  / {len(y)} = {100*y.mean():.1f}%)")

    predictor = BlunderPredictor(lr=args.lr)
    history = predictor.fit(X, y, epochs=args.epochs, verbose=True)
    predictor.save(args.out)

    # Quick eval on last 10% as holdout (already split inside fit, but let's report)
    final_auc = history["val_auc"][-1]
    print(f"\nFinal validation AUC: {final_auc:.4f}")
    print(f"Model saved to: {args.out}")


# ------------------------------------------------------------------ #
#  Command: predict                                                   #
# ------------------------------------------------------------------ #

def cmd_predict(args):
    from blunder_model import BlunderPredictor
    from engine import extract_features

    board = chess.Board(args.fen)
    predictor = BlunderPredictor()
    predictor.load(args.model)
    prob = predictor.predict(board)
    print(f"\nFEN  : {args.fen}")
    print(f"Turn : {'White' if board.turn == chess.WHITE else 'Black'}")
    print(board)
    print(f"\n  Blunder probability: {prob:.1%}")
    if prob >= 0.6:
        print("  ⚠  High blunder risk — slow down and calculate!")
    elif prob >= 0.35:
        print("  ⚡ Moderate complexity — think carefully.")
    else:
        print("  ✓ Position looks manageable.")


# ------------------------------------------------------------------ #
#  Command: play (live engine suggestions)                            #
# ------------------------------------------------------------------ #

def cmd_play(args):
    from engine import StockfishEngine

    board = chess.Board()
    print("\n♟  Interactive game — enter moves in SAN or UCI format.")
    print("   Commands: 'undo', 'hint', 'eval', 'quit'\n")

    with StockfishEngine(threads=args.threads) as engine:
        while not board.is_game_over():
            print(board)
            turn = "White" if board.turn == chess.WHITE else "Black"
            user = input(f"\n  {turn} to move > ").strip().lower()

            if user == "quit":
                break
            elif user == "undo":
                if len(board.move_stack) >= 2:
                    board.pop(); board.pop()
                    print("  ↩  Undid last two half-moves.")
                continue
            elif user == "hint":
                best = engine.best_move(board, time_limit=1.0)
                print(f"  💡 Hint: {board.san(best)}")
                continue
            elif user == "eval":
                ev = engine.analyse(board, depth=16)[0]
                print(f"  Eval: {ev.score_float:+.2f}  best={ev.best_move}")
                continue
            else:
                try:
                    move = board.parse_san(user) if len(user) < 5 else chess.Move.from_uci(user)
                    if move not in board.legal_moves:
                        raise ValueError("illegal")
                    board.push(move)
                except Exception:
                    print("  ✗ Invalid or illegal move.")
                    continue

    print("\n  Game over:", board.result())


# ------------------------------------------------------------------ #
#  Argument parser                                                    #
# ------------------------------------------------------------------ #

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="chess_system",
        description="Chess Engine + Training System",
    )
    sub = p.add_subparsers(dest="command", required=True)

    # analyse
    pa = sub.add_parser("analyse", help="Annotate a PGN game")
    pa.add_argument("--pgn",     required=True, help="Path to .pgn file")
    pa.add_argument("--depth",   type=int, default=18)
    pa.add_argument("--threads", type=int, default=2)
    pa.add_argument("--json",    action="store_true", help="Also print JSON summary")

    # drill
    pd = sub.add_parser("drill", help="Interactive opening trainer")
    pd.add_argument("--colour",      default="white", choices=["white", "black"])
    pd.add_argument("--rounds",      type=int, default=10)
    pd.add_argument("--repertoire",  default=None, help="Optional .pgn repertoire file")

    # train
    pt = sub.add_parser("train", help="Train blunder prediction model")
    pt.add_argument("--pgn",       required=True)
    pt.add_argument("--out",       default="blunder_model.pt")
    pt.add_argument("--epochs",    type=int, default=50)
    pt.add_argument("--depth",     type=int, default=14)
    pt.add_argument("--threads",   type=int, default=2)
    pt.add_argument("--max-games", type=int, default=500, dest="max_games")
    pt.add_argument("--lr",        type=float, default=1e-3)

    # predict
    pp = sub.add_parser("predict", help="Predict blunder probability for a FEN")
    pp.add_argument("--fen",   required=True)
    pp.add_argument("--model", default="blunder_model.pt")

    # play
    pl = sub.add_parser("play", help="Interactive game with engine hints")
    pl.add_argument("--threads", type=int, default=2)

    return p


def interactive_menu():
    """Friendly menu shown when no subcommand is given."""
    print("""
╔══════════════════════════════════════════╗
║       ♟  Chess Engine + Trainer  ♟       ║
╚══════════════════════════════════════════╝

  1. Analyse a PGN game
  2. Opening drill
  3. Train blunder model
  4. Predict blunder risk (FEN)
  5. Play with engine hints
  6. Exit
""")
    choice = input("  Select option [1-6]: ").strip()

    if choice == "1":
        pgn  = input("  PGN file path: ").strip()
        depth = input("  Depth [18]: ").strip() or "18"

        class A: pass
        args = A()
        args.pgn = pgn
        args.depth = int(depth)
        args.threads = 2
        args.json = False
        cmd_analyse(args)

    elif choice == "2":
        colour = input("  Your colour [white/black]: ").strip() or "white"
        rounds = input("  Number of rounds [10]: ").strip() or "10"
        rep    = input("  Repertoire PGN (leave blank for built-in): ").strip() or None

        class A: pass
        args = A()
        args.colour = colour
        args.rounds = int(rounds)
        args.repertoire = rep
        cmd_drill(args)

    elif choice == "3":
        pgn   = input("  PGN database path: ").strip()
        games = input("  Max games [500]: ").strip() or "500"
        ep    = input("  Epochs [50]: ").strip() or "50"
        out   = input("  Model output path [blunder_model.pt]: ").strip() or "blunder_model.pt"

        class A: pass
        args = A()
        args.pgn = pgn
        args.max_games = int(games)
        args.epochs = int(ep)
        args.out = out
        args.depth = 14
        args.threads = 2
        args.lr = 1e-3
        cmd_train(args)

    elif choice == "4":
        fen   = input("  FEN string: ").strip()
        model = input("  Model path [blunder_model.pt]: ").strip() or "blunder_model.pt"

        class A: pass
        args = A()
        args.fen = fen
        args.model = model
        cmd_predict(args)

    elif choice == "5":
        class A: pass
        args = A()
        args.threads = 2
        cmd_play(args)

    elif choice == "6":
        print("  Goodbye! ♟")
    else:
        print("  Invalid choice.")


if __name__ == "__main__":
    parser = build_parser()

    # Show interactive menu when called with no arguments
    if len(sys.argv) == 1:
        interactive_menu()
        sys.exit(0)

    args = parser.parse_args()

    dispatch = {
        "analyse": cmd_analyse,
        "drill":   cmd_drill,
        "train":   cmd_train,
        "predict": cmd_predict,
        "play":    cmd_play,
    }
    dispatch[args.command](args)
