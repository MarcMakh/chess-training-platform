# Chess Training Platform

A desktop application for structured chess training and deep game analysis, built in Python with Tkinter. Integrates Stockfish (via UCI), a custom PyTorch blunder predictor, spaced repetition scheduling, and a Claude API-powered voice coach.

---

## What It Does

This is a personal training tool, not a chess bot. It does not play games online or automate moves on any platform. It is a local analysis and learning environment.

**Core features:**

- **Engine analysis** — Wraps Stockfish via the UCI protocol. Sends position/move commands, parses `info` and `bestmove` responses, and surfaces evaluation data as Python objects (`PositionEval`, `chess.Move`)
- **Blunder predictor** — A PyTorch MLP trained on positional feature vectors that estimates the probability of a blunder *before* a move is played, not after
- **Spaced repetition (SRS)** — Custom scheduling algorithm applied to a puzzle bank; surfaces puzzles based on historical performance to target specific weaknesses
- **Voice coach** — Claude API generates commentary and post-game narrative; Edge TTS delivers it as audio
- **Game import** — Reads game history from Lichess (NDJSON) and Chess.com (JSON) via their public APIs; parses PGN and runs local analysis
- **Analysis suite** — Accuracy scoring (CPL), move classification (brilliant / good / inaccuracy / blunder), opening library, endgame positions, famous games database

---

## Architecture

```
chess_training_platform/
├── engine.py          # Stockfish subprocess wrapper (UCI protocol)
├── predictor.py       # PyTorch MLP blunder prediction model
├── srs.py             # Spaced repetition scheduler and puzzle bank
├── coach.py           # Claude API + Edge TTS voice commentary
├── importer.py        # Lichess / Chess.com API integration and PGN parser
├── analysis.py        # Accuracy, CPL, move classification logic
├── database.py        # Opening library, endgame positions, famous games
└── gui.py             # 25-tab Tkinter interface
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| GUI | Python · Tkinter |
| Chess logic | python-chess |
| Engine communication | UCI protocol (Stockfish subprocess) |
| ML | PyTorch |
| Voice | Claude API · Edge TTS |
| Data | Lichess API · Chess.com API · PGN parsing |
| Audio | Various Python audio libraries |

---

## Setup

**Requirements:**
- Python 3.10+
- [Stockfish](https://stockfishchess.org/download/) installed and accessible on your system PATH
- An Anthropic API key (for voice coach features)

**Install dependencies:**
```bash
pip install -r requirements.txt
```

**Run:**
```bash
python gui.py
```

---

## Notes

- Stockfish is not included in this repository. Download it separately from [stockfishchess.org](https://stockfishchess.org/download/)
- The blunder predictor ships without pre-trained weights; see `predictor.py` for training instructions
- Lichess and Chess.com integrations use public read-only APIs — no credentials required

---

## Author

[MarcMakh](https://github.com/MarcMakh) · [LinkedIn](https://www.linkedin.com/in/marc-makhoul-b40965135/)
