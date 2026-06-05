"""
ai_analysis.py — AI-powered chess analysis features.

Four features, all using Claude claude-sonnet-4-6 (best quality/cost balance):
  1. post_game_review()      — narrative game review after completion
  2. opening_prep_report()   — opening strengths/weaknesses from game history
  3. pattern_recognition()   — identifies recurring mistake patterns
  4. generate_lesson()       — creates a structured lesson on a chosen topic

Falls back to rule-based text if no API key is configured.
Cost: ~1-3 cents per full game review with Sonnet 4.6.
     ~0.1 cents per move comment with Haiku 4.5 (used in voice_coach.py).
"""

import json
import random
import chess
import chess.pgn
from pathlib import Path
from collections import Counter, defaultdict
from typing import Optional

# ── Model choice ───────────────────────────────────────────────────────
# Haiku for fast/cheap commentary (voice_coach.py)
# Sonnet for deeper analysis (this module)
ANALYSIS_MODEL  = "claude-sonnet-4-6"
COMMENT_MODEL   = "claude-haiku-4-5-20251001"

BASE = Path(__file__).parent


def _claude_client(api_key: str):
    try:
        import anthropic
        return anthropic.Anthropic(api_key=api_key)
    except ImportError:
        return None


def _call(client, system: str, prompt: str, max_tokens: int = 600) -> str:
    """Make a Claude API call, return text or raise."""
    resp = client.messages.create(
        model=ANALYSIS_MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    return resp.content[0].text.strip()


# ══════════════════════════════════════════════════════════════════════
# 1. POST-GAME FULL REVIEW
# ══════════════════════════════════════════════════════════════════════

REVIEW_SYSTEM = """You are Coach Arthur, a warm experienced chess coach of 40 years.
Write a post-game review as if sitting with your student after the game.
Be specific about what happened on the board — name the moments, explain the ideas.
Use plain English, no algebraic notation. Maximum 200 words.
Structure: 1) Opening phase (2-3 sentences). 2) Where the game turned (2-3 sentences).
3) The key lesson from this game (1-2 sentences). Warm but honest tone."""


def post_game_review(
    annotations: list,
    result: str,
    opening: str,
    api_key: str = "",
    player_colour: str = "white",
) -> dict:
    """
    Generate a full narrative post-game review.

    annotations: list of AnnotatedMove (from classifier.py)
    result:      "win" / "loss" / "draw"
    opening:     opening name string
    api_key:     Anthropic API key (falls back to rule-based if empty)

    Returns dict with keys: narrative, worst_moment, best_moment, lesson, accuracy
    """
    if not annotations:
        return _fallback_review(result, opening)

    # Build summary stats
    cpls       = [a.centipawn_loss if hasattr(a,'centipawn_loss') else a.get('centipawn_loss',0)
                  for a in annotations]
    qualities  = [a.quality.value if hasattr(a,'quality') else a.get('quality','good')
                  for a in annotations]
    blunders   = [(i, a) for i,a in enumerate(annotations)
                  if (a.quality.value if hasattr(a,'quality') else a.get('quality','')) == 'blunder']
    mistakes   = [(i, a) for i,a in enumerate(annotations)
                  if (a.quality.value if hasattr(a,'quality') else a.get('quality','')) == 'mistake']
    bests      = [(i, a) for i,a in enumerate(annotations)
                  if (a.quality.value if hasattr(a,'quality') else a.get('quality','')) == 'best']

    avg_cpl   = sum(cpls)/len(cpls) if cpls else 0
    import math
    accuracy  = max(0, 103.1668 * math.exp(-0.04354 * avg_cpl) - 3.1669)

    worst_ann = max(annotations, key=lambda a: a.centipawn_loss if hasattr(a,'centipawn_loss') else a.get('centipawn_loss',0))
    worst_san = worst_ann.move_san if hasattr(worst_ann,'move_san') else worst_ann.get('move_san','?')
    worst_cpl = worst_ann.centipawn_loss if hasattr(worst_ann,'centipawn_loss') else worst_ann.get('centipawn_loss',0)

    best_ann  = None
    if bests:
        best_ann = bests[0][1]
    best_san  = (best_ann.move_san if best_ann and hasattr(best_ann,'move_san')
                 else best_ann.get('move_san','?') if best_ann else '—')

    # Try AI review
    client = _claude_client(api_key)
    narrative = None
    if client and api_key:
        try:
            # Build a concise game summary for the prompt
            summary_lines = []
            for i, ann in enumerate(annotations[:40]):  # first 40 moves max
                q = ann.quality.value if hasattr(ann,'quality') else ann.get('quality','good')
                s = ann.move_san if hasattr(ann,'move_san') else ann.get('move_san','?')
                c = ann.colour if hasattr(ann,'colour') else ann.get('colour','white')
                mn= ann.move_number if hasattr(ann,'move_number') else ann.get('move_number',i//2+1)
                if q in ('blunder','mistake','best','brilliant'):
                    summary_lines.append(f"Move {mn} ({c[0].upper()}): {s} [{q}]")

            prompt = (
                f"Student played {'White' if player_colour=='white' else 'Black'}. "
                f"Opening: {opening or 'unknown'}. "
                f"Result: {result}. Accuracy: {accuracy:.1f}%. "
                f"Blunders: {len(blunders)}. Mistakes: {len(mistakes)}. "
                f"Worst move: {worst_san} ({worst_cpl:.0f} centipawn loss). "
                f"Key moments: {'; '.join(summary_lines[:8])}. "
                f"Write the post-game review."
            )
            narrative = _call(client, REVIEW_SYSTEM, prompt, max_tokens=320)
        except Exception:
            pass

    if not narrative:
        narrative = _fallback_review_text(result, opening, accuracy,
                                           len(blunders), len(mistakes),
                                           worst_san, worst_cpl)
    return {
        "narrative":   narrative,
        "accuracy":    round(accuracy, 1),
        "avg_cpl":     round(avg_cpl, 1),
        "blunders":    len(blunders),
        "mistakes":    len(mistakes),
        "worst_move":  worst_san,
        "worst_cpl":   round(worst_cpl, 1),
        "best_move":   best_san,
        "result":      result,
        "opening":     opening,
    }


def _fallback_review_text(result, opening, accuracy, blunders, mistakes,
                           worst_san, worst_cpl):
    if accuracy >= 90:
        quality = "an outstanding performance"
    elif accuracy >= 75:
        quality = "a solid game"
    elif accuracy >= 55:
        quality = "a mixed performance"
    else:
        quality = "a tough game with some costly errors"

    lines = [f"That was {quality} — {accuracy:.1f}% accuracy overall."]
    if opening:
        lines.append(f"You played the {opening}, which gave you a reasonable start.")
    if blunders > 0:
        lines.append(f"The game had {blunders} blunder{'s' if blunders>1 else ''} — "
                     f"the worst was {worst_san}, costing about {worst_cpl:.0f} centipawns. "
                     f"Always ask yourself: what can my opponent do after this move?")
    elif mistakes > 0:
        lines.append(f"No outright blunders, but {mistakes} mistake{'s' if mistakes>1 else ''} "
                     f"let your opponent back into the game.")
    else:
        lines.append("Clean play — you avoided serious errors throughout.")

    result_line = {
        "win":  "A deserved win. Build on this.",
        "loss": "A loss, but every defeat is a lesson. Review the moment the game turned.",
        "draw": "A draw. Solid defence, but look for moments you could have pressed harder.",
    }.get(result, "")
    if result_line:
        lines.append(result_line)
    return " ".join(lines)


def _fallback_review(result, opening):
    return {
        "narrative": _fallback_review_text(result, opening, 0, 0, 0, "—", 0),
        "accuracy": 0, "avg_cpl": 0, "blunders": 0, "mistakes": 0,
        "worst_move": "—", "worst_cpl": 0, "best_move": "—",
        "result": result, "opening": opening,
    }


# ══════════════════════════════════════════════════════════════════════
# 2. OPENING PREPARATION REPORT
# ══════════════════════════════════════════════════════════════════════

OPENING_REPORT_SYSTEM = """You are Coach Arthur, an experienced chess coach.
Based on the player's opening statistics, write a short opening preparation report.
Be specific about which openings to study and why. Maximum 150 words.
Plain English, no algebraic notation. Warm, direct coaching tone."""


def opening_prep_report(stats_db, api_key: str = "") -> dict:
    """
    Analyse opening performance from StatsDB.
    Returns dict with: report (narrative), best_opening, worst_opening,
                       recommendations (list of strings), opening_stats (dict).
    """
    games = stats_db.games
    if not games:
        return {
            "report": "Play more games to generate your opening report.",
            "best_opening": None,
            "worst_opening": None,
            "recommendations": ["Play at least 10 games to generate statistics."],
            "opening_stats": {},
        }

    # Aggregate per opening
    opening_stats = defaultdict(lambda: {"games":0,"wins":0,"losses":0,"draws":0,
                                          "total_accuracy":0.0,"blunders":0})
    for g in games:
        op = g.get("opening","") or "Unknown"
        s  = opening_stats[op]
        s["games"]          += 1
        s["total_accuracy"] += g.get("accuracy", 0)
        s["blunders"]       += g.get("blunders", 0)
        r = g.get("result","draw")
        if r=="win":   s["wins"]   += 1
        elif r=="loss":s["losses"] += 1
        else:          s["draws"]  += 1

    # Convert to plain dicts with derived stats
    result = {}
    for op, s in opening_stats.items():
        n = s["games"]
        result[op] = {
            "games":       n,
            "wins":        s["wins"],
            "losses":      s["losses"],
            "draws":       s["draws"],
            "win_rate":    round(100 * s["wins"] / n, 1),
            "avg_accuracy":round(s["total_accuracy"] / n, 1),
            "avg_blunders":round(s["blunders"] / n, 1),
        }

    # Sort by games played (need at least 2 to be meaningful)
    played = {k:v for k,v in result.items() if v["games"]>=2}
    if not played:
        played = result

    best    = max(played.items(), key=lambda x: x[1]["win_rate"])   if played else None
    worst   = min(played.items(), key=lambda x: x[1]["win_rate"])   if played else None
    shakiest= max(played.items(), key=lambda x: x[1]["avg_blunders"]) if played else None

    # Rule-based recommendations
    recommendations = []
    if best:
        recommendations.append(
            f"Your best opening is {best[0]} with a {best[1]['win_rate']}% win rate — keep playing it.")
    if worst and worst[0] != (best[0] if best else ""):
        recommendations.append(
            f"You struggle with the {worst[0]} ({worst[1]['win_rate']}% win rate). "
            f"Study the key ideas or consider switching.")
    if shakiest and shakiest[1]["avg_blunders"] >= 1.5:
        recommendations.append(
            f"You average {shakiest[1]['avg_blunders']:.1f} blunders per game in the "
            f"{shakiest[0]} — the positions may be too complex. Simplify or study it more.")

    total_games = len(games)
    if total_games < 20:
        recommendations.append(
            f"You have {total_games} games recorded. Play at least 20 for reliable statistics.")

    # Try AI narrative
    narrative = None
    client    = _claude_client(api_key)
    if client and api_key and played:
        try:
            stats_summary = "; ".join(
                f"{op}: {s['games']}g {s['win_rate']}%wr {s['avg_accuracy']:.0f}%acc"
                for op, s in sorted(played.items(),
                                    key=lambda x: -x[1]['games'])[:6]
            )
            prompt = (f"Player's opening stats: {stats_summary}. "
                      f"Write a concise opening preparation report.")
            narrative = _call(client, OPENING_REPORT_SYSTEM, prompt, max_tokens=250)
        except Exception:
            pass

    if not narrative:
        parts = [f"Based on your {total_games} games, here is your opening breakdown."]
        if best:
            parts.append(
                f"Your strongest opening is the {best[0]} with a {best[1]['win_rate']}% win rate "
                f"and {best[1]['avg_accuracy']:.0f}% accuracy.")
        if worst and worst[0] != (best[0] if best else ""):
            parts.append(
                f"The {worst[0]} has been your weakest area at {worst[1]['win_rate']}% win rate.")
        narrative = " ".join(parts)

    return {
        "report":          narrative,
        "best_opening":    best[0]  if best  else None,
        "worst_opening":   worst[0] if worst else None,
        "recommendations": recommendations,
        "opening_stats":   result,
    }


# ══════════════════════════════════════════════════════════════════════
# 3. PATTERN RECOGNITION
# ══════════════════════════════════════════════════════════════════════

PATTERN_SYSTEM = """You are Coach Arthur, an experienced chess coach.
Identify 3-4 specific recurring patterns from this player's mistake history.
For each pattern: name it, explain when it happens, give one concrete drill to fix it.
Be specific and actionable. Maximum 200 words total. Plain English, no notation."""


def pattern_recognition(mistakes_db, stats_db=None, api_key: str = "") -> dict:
    """
    Analyse recurring mistake patterns from MistakeDB + StatsDB.
    Returns dict with: patterns (list of dicts), summary, recommendations.
    """
    items = mistakes_db.items
    if not items:
        return {
            "patterns":        [],
            "summary":         "No mistakes recorded yet. Play games with Coach Mode on to build your mistake database.",
            "recommendations": [],
        }

    # ── Rule-based pattern detection ──────────────────────────────────
    quality_counts  = Counter(i.get("quality","") for i in items)
    opening_counts  = Counter(i.get("opening","Unknown") for i in items if i.get("opening"))
    phase_patterns  = defaultdict(int)
    back_rank       = 0
    missed_captures = 0
    knight_blunders = 0

    for item in items:
        fen   = item.get("fen","")
        move  = item.get("move","")
        best  = item.get("best","")
        opening = item.get("opening","")

        # Detect phase from move number (rough)
        try:
            b  = chess.Board(fen)
            mn = b.fullmove_number
            if mn <= 10:   phase_patterns["opening"] += 1
            elif mn <= 25: phase_patterns["middlegame"] += 1
            else:          phase_patterns["endgame"] += 1
        except Exception:
            pass

        # Back rank detection
        try:
            b = chess.Board(fen)
            if b.turn == chess.WHITE:
                rank = chess.square_rank(chess.Move.from_uci(best).to_square) if best else -1
                if rank == 0 or rank == 7:
                    back_rank += 1
        except Exception:
            pass

        # Knight blunders (knight moved to an attacked square)
        try:
            b = chess.Board(fen)
            mv = chess.Move.from_uci(move)
            piece = b.piece_at(mv.from_square)
            if piece and piece.piece_type == chess.KNIGHT:
                b.push(mv)
                if b.is_attacked_by(not b.turn, mv.to_square):
                    knight_blunders += 1
        except Exception:
            pass

    # Most blunder-prone phase
    worst_phase = max(phase_patterns, key=phase_patterns.get) if phase_patterns else "middlegame"
    worst_opening = opening_counts.most_common(1)[0][0] if opening_counts else None

    # Build rule-based patterns
    patterns = []

    if quality_counts.get("blunder",0) > quality_counts.get("mistake",0):
        patterns.append({
            "name":   "Hanging pieces",
            "detail": f"You have {quality_counts.get('blunder',0)} recorded blunders — "
                      f"most involve leaving pieces undefended or missing captures. "
                      f"Before every move ask: can my opponent take anything for free?",
            "drill":  "Spend 10 minutes on 'hanging piece' puzzles before each session.",
        })

    if worst_phase and phase_patterns.get(worst_phase,0) >= 3:
        phase_advice = {
            "opening":    "Focus on development — get knights and bishops out before moving the same piece twice.",
            "middlegame": "Slow down in complex positions. Use the candidate moves method: list 3 options before committing.",
            "endgame":    "Study king and pawn endgames — your king needs to become active in the endgame.",
        }
        patterns.append({
            "name":   f"{worst_phase.capitalize()} mistakes",
            "detail": f"Most of your mistakes ({phase_patterns[worst_phase]}) happen in the {worst_phase}. " + phase_advice[worst_phase],
            "drill":  f"Do 5 {worst_phase} puzzles from the Puzzles tab every session.",
        })

    if back_rank >= 3:
        patterns.append({
            "name":   "Back rank vulnerability",
            "detail": f"You have missed {back_rank} back rank threats. "
                      f"Your king needs a flight square — push a pawn (h3 or g3) after castling.",
            "drill":  "Filter the Lichess Puzzles tab by 'backRankMate' theme.",
        })

    if knight_blunders >= 2:
        patterns.append({
            "name":   "Knight placement",
            "detail": f"You have moved knights to squares where they can be immediately captured ({knight_blunders} times). "
                      f"Always check if the destination square is attacked before jumping a knight.",
            "drill":  "In each game, hover over a knight's destination and count how many pieces attack it.",
        })

    if worst_opening and opening_counts[worst_opening] >= 3:
        patterns.append({
            "name":   f"Recurring problems in the {worst_opening}",
            "detail": f"You have made {opening_counts[worst_opening]} recorded mistakes when playing the {worst_opening}. "
                      f"The positions may be reaching unfamiliar territory early.",
            "drill":  "Study the main ideas of the {worst_opening} in the Database tab — look at a grandmaster game in that opening.",
        })

    # Keep top 4
    patterns = patterns[:4]

    # Try AI narrative
    summary = None
    client  = _claude_client(api_key)
    if client and api_key and items:
        try:
            mistake_summary = (
                f"{len(items)} total mistakes recorded. "
                f"Blunders: {quality_counts.get('blunder',0)}, "
                f"Mistakes: {quality_counts.get('mistake',0)}. "
                f"Worst phase: {worst_phase} ({phase_patterns.get(worst_phase,0)} mistakes). "
                + (f"Most common opening for mistakes: {worst_opening}. " if worst_opening else "")
                + (f"Back rank misses: {back_rank}. " if back_rank else "")
                + (f"Knight blunders: {knight_blunders}. " if knight_blunders else "")
            )
            prompt = f"Player mistake analysis: {mistake_summary} Identify patterns and suggest improvements."
            summary = _call(client, PATTERN_SYSTEM, prompt, max_tokens=320)
        except Exception:
            pass

    if not summary:
        if patterns:
            summary = (f"Based on {len(items)} recorded mistakes, here are your main patterns: "
                       + "; ".join(p["name"] for p in patterns) + ".")
        else:
            summary = (f"You have {len(items)} mistakes recorded. "
                       f"Keep playing to build a larger sample for pattern analysis.")

    recommendations = [p["drill"] for p in patterns]

    return {
        "patterns":        patterns,
        "summary":         summary,
        "recommendations": recommendations,
        "stats": {
            "total_mistakes": len(items),
            "blunders":      quality_counts.get("blunder",0),
            "mistakes":      quality_counts.get("mistake",0),
            "worst_phase":   worst_phase,
        },
    }


# ══════════════════════════════════════════════════════════════════════
# 4. LESSON PLANS
# ══════════════════════════════════════════════════════════════════════

LESSON_SYSTEM = """You are Coach Arthur, an experienced chess coach writing a structured lesson.
Write a lesson with these sections, separated by newlines:
INTRO: 2-3 sentences explaining the topic and why it matters.
KEY IDEA 1: name + explanation (2-3 sentences).
KEY IDEA 2: name + explanation (2-3 sentences).
KEY IDEA 3: name + explanation (2-3 sentences).
PRACTICE: 2-3 specific exercises to drill this skill.
SUMMARY: 1 memorable takeaway sentence.
Plain English, no algebraic notation. Total max 300 words."""

LESSON_TOPICS = {
    "Attacking the King": {
        "desc": "How to identify and exploit weaknesses around the enemy king",
        "ideas": [
            ("Open files toward the king", "Rooks and queens need open lines to attack. If the king has castled kingside, try to open the g or h file by advancing pawns or sacrificing a piece."),
            ("The piece sacrifice", "Sometimes a bishop or knight can be sacrificed on h6 or g7 to strip away the king's pawn cover. The resulting attack often more than compensates."),
            ("Cut off the king's defenders", "Remove the pieces that guard the king — especially the knight on f6 or the bishop on g7 — before launching the final assault."),
        ],
        "practice": ["Do 10 'attack the king' puzzles", "Play 5 games and aim to launch a kingside attack every game", "Study the Immortal Game (Anderssen vs Kieseritzky, 1851) in the Database tab"],
    },
    "Endgame Fundamentals": {
        "desc": "The essential endgame skills every club player must master",
        "ideas": [
            ("King activation", "In the endgame the king becomes a powerful fighting piece. March it toward the centre or toward passed pawns — it should never stay in the corner."),
            ("The opposition", "When two kings face each other with one square between them and it is your opponent's turn, you have the opposition. Use it to escort pawns to promotion."),
            ("Rook endgame principles", "In rook endgames, place your rook behind passed pawns — yours and your opponent's. Active rooks win; passive rooks lose."),
        ],
        "practice": ["Work through all positions in the Endgame Trainer tab", "Study the Lucena and Philidor positions", "Play 5 games and try to reach a pawn endgame"],
    },
    "Piece Coordination": {
        "desc": "Making all your pieces work together as a team",
        "ideas": [
            ("Avoid doubled pieces on the same line", "Two pieces on the same rank, file, or diagonal can both be pinned or attacked at once. Spread your forces."),
            ("The outpost", "A square in the opponent's half of the board that cannot be attacked by an enemy pawn is an outpost. A knight planted there is extremely powerful."),
            ("Overloaded defenders", "When one piece defends two things at once, it is overloaded. Attack both targets and one of them must fall."),
        ],
        "practice": ["Find 10 'pin' puzzles in the Lichess Puzzles tab", "In your next 5 games, identify your worst-placed piece and improve it every turn", "Study Nimzowitsch's games for masterclass piece placement"],
    },
    "Tactical Patterns": {
        "desc": "The five core tactics that decide most games at club level",
        "ideas": [
            ("The fork", "One piece attacks two enemy pieces simultaneously. Knights are the best forkers — they attack in eight directions at once."),
            ("The pin", "A piece is pinned when moving it would expose a more valuable piece behind it. Absolute pins involve the king; relative pins involve a lesser piece."),
            ("The skewer", "The opposite of a pin — you attack a valuable piece and when it moves, you capture the less valuable piece behind it."),
        ],
        "practice": ["Do 20 'fork' puzzles, then 20 'pin' puzzles", "In each game, ask on every move: am I creating a fork, pin, or skewer?", "Use the Spaced Repetition tab to drill positions where you missed tactics"],
    },
    "Pawn Structure": {
        "desc": "Understanding the skeleton of your position — the pawns",
        "ideas": [
            ("Passed pawns", "A pawn with no enemy pawn in front of it on the same or adjacent file is passed. It must be pushed — passed pawns are a decisive advantage in the endgame."),
            ("Weak pawns", "Isolated, doubled, and backward pawns cannot be defended by other pawns. Avoid creating them; target your opponent's."),
            ("Pawn breaks", "A pawn advance that opens the position is called a pawn break. Knowing when to play it — and when your opponent will play theirs — is a major strategic skill."),
        ],
        "practice": ["Play 5 games and draw your pawn structure before and after each exchange", "Study the isolated queen's pawn positions to understand dynamic pawn play", "Find 10 'endgame' puzzles involving passed pawns in the Lichess tab"],
    },
    "Opening Principles": {
        "desc": "The core ideas behind the first 10-15 moves of any chess game",
        "ideas": [
            ("Control the centre", "The four central squares — e4, e5, d4, d5 — are the most important on the board. Control them with pawns or pieces from the very first move."),
            ("Develop your minor pieces", "Get your knights and bishops off the back rank in the first 5-6 moves. Do not move the same piece twice unless forced."),
            ("King safety", "Castle early, ideally before move 10. A king in the centre is a target. Once castled, do not advance the pawns in front of your king without good reason."),
        ],
        "practice": ["Play 10 rapid games and count how many pieces you develop in the first 6 moves", "Try the Opening Drill tab for your favourite opening", "Study the Opera Game (Morphy vs Duke of Brunswick) in the Database tab"],
    },
    "Calculation": {
        "desc": "How to see ahead accurately and avoid blunders",
        "ideas": [
            ("Candidate moves", "Before deciding on a move, list your 3 best options. Then analyse each one. Never move until you have considered alternatives."),
            ("Check captures and checks", "Start your calculation by looking at all forcing moves — checks, captures, and threats. These narrow the tree of variations dramatically."),
            ("The blunder check", "Before playing any move, ask: what can my opponent do now? Is anything hanging? Does my move create a weakness? This 5-second habit eliminates most blunders."),
        ],
        "practice": ["Use the Blunder Predictor tab on positions where you struggled", "Review your blunders in the Spaced Repetition tab and identify where your calculation went wrong", "Solve 5 puzzles per day without moving pieces — calculate in your head only"],
    },
    "Rook Endgames": {
        "desc": "The most common endgame type — rook vs rook endings are notoriously tricky",
        "ideas": [
            ("Rooks belong behind passed pawns", "Whether it is yours or your opponent's, put your rook behind the passed pawn. If yours, it pushes the pawn. If theirs, it restrains it."),
            ("The Lucena position", "When you have a rook and pawn vs rook, the Lucena technique wins by building a bridge to shelter your king from checks. Learn it by heart."),
            ("The Philidor defence", "The defending side in rook endgames should use the Philidor method: rook on the sixth rank, cut off the enemy king, then switch to the back rank when the pawn advances."),
        ],
        "practice": ["Work through all rook ending positions in the Endgame Trainer", "Look up the Lucena and Philidor positions in the Tablebase tab", "Play out rook vs rook + pawn endgames against the engine set to Beginner level"],
    },
}


def generate_lesson(topic: str, api_key: str = "") -> dict:
    """
    Generate a structured lesson on a chess topic.

    Returns dict with: title, intro, key_ideas (list), practice (list),
                       summary, content (full text).
    """
    topic_data = LESSON_TOPICS.get(topic, {})
    client     = _claude_client(api_key)

    # Try AI lesson first
    content = None
    if client and api_key:
        try:
            prompt = f"Write a chess lesson on: {topic}"
            if topic_data.get("desc"):
                prompt += f". Focus: {topic_data['desc']}"
            content = _call(client, LESSON_SYSTEM, prompt, max_tokens=500)
        except Exception:
            pass

    # Parse AI content or build from template
    if content:
        # Try to extract sections
        intro      = _extract_section(content, "INTRO")
        key_ideas  = _extract_key_ideas(content)
        practice   = _extract_section_list(content, "PRACTICE")
        summary    = _extract_section(content, "SUMMARY")
    else:
        # Rule-based fallback from template
        td        = topic_data
        intro     = td.get("desc","") + " This lesson covers the essential ideas."
        key_ideas = [{"name":k, "text":v} for k,v in td.get("ideas",[])]
        practice  = td.get("practice", ["Practise this in your next 5 games."])
        summary   = f"Master {topic.lower()} and your chess will improve immediately."
        content   = _build_lesson_text(topic, intro, key_ideas, practice, summary)

    return {
        "title":     topic,
        "intro":     intro or topic_data.get("desc",""),
        "key_ideas": key_ideas,
        "practice":  practice,
        "summary":   summary or "",
        "content":   content,
    }


def _extract_section(text: str, heading: str) -> str:
    for line in text.split("\n"):
        if line.startswith(heading + ":"):
            return line[len(heading)+1:].strip()
    return ""


def _extract_key_ideas(text: str) -> list:
    ideas = []
    for i in range(1, 5):
        heading = f"KEY IDEA {i}"
        for line in text.split("\n"):
            if line.startswith(heading + ":"):
                raw = line[len(heading)+1:].strip()
                if ":" in raw:
                    name, detail = raw.split(":", 1)
                    ideas.append({"name": name.strip(), "text": detail.strip()})
                else:
                    ideas.append({"name": f"Idea {i}", "text": raw})
    return ideas


def _extract_section_list(text: str, heading: str) -> list:
    items = []
    in_section = False
    for line in text.split("\n"):
        if line.startswith(heading + ":"):
            rest = line[len(heading)+1:].strip()
            if rest:
                items.append(rest)
            in_section = True
        elif in_section:
            line = line.strip()
            if line and not any(line.startswith(h+":") for h in
                                ["INTRO","KEY IDEA","SUMMARY","PRACTICE"]):
                items.append(line.lstrip("-•123456789. "))
            elif any(line.startswith(h+":") for h in ["INTRO","KEY IDEA","SUMMARY"]):
                break
    return items or ["Practise this topic in your next 5 games."]


def _build_lesson_text(topic, intro, key_ideas, practice, summary):
    parts = [f"LESSON: {topic}", "", f"INTRO: {intro}", ""]
    for i, ki in enumerate(key_ideas, 1):
        parts.append(f"KEY IDEA {i}: {ki['name']}: {ki['text']}")
    parts += ["", "PRACTICE:"] + [f"  - {p}" for p in practice]
    parts += ["", f"SUMMARY: {summary}"]
    return "\n".join(parts)


def get_lesson_topics() -> list:
    return list(LESSON_TOPICS.keys())
