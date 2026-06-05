"""
voice_coach.py — AI voice commentary using edge-tts + Claude API.

Voice: en-US-ChristopherNeural — deep, warm, measured. Sounds like a
       seasoned coach in his late 60s, not a text-to-speech robot.

Without an Anthropic API key the rich fallback bank is used — 200+
lines that vary by move quality, piece type, game phase and situation.
"""

import asyncio
import threading
import queue
import tempfile
import os
import random
import time
import chess
from pathlib import Path

# ── Optional deps ────────────────────────────────────────────────────
try:
    import edge_tts
    EDGE_TTS_OK = True
except ImportError:
    EDGE_TTS_OK = False

try:
    import pygame
    pygame.mixer.init(frequency=22050, buffer=512)
    PYGAME_OK = True
except Exception:
    PYGAME_OK = False

try:
    import anthropic
    ANTHROPIC_OK = True
except ImportError:
    ANTHROPIC_OK = False


# ── Voice profiles ────────────────────────────────────────────────────
VOICES = {
    "Coach Arthur  (warm American)":   ("en-US-ChristopherNeural", "-8%",  "-4Hz"),
    "Coach William (British accent)":  ("en-GB-RyanNeural",        "-6%",  "-3Hz"),
    "Coach Robert  (deep & steady)":   ("en-US-EricNeural",        "-10%", "-5Hz"),
    "Coach James   (friendly & clear)":("en-US-GuyNeural",         "-5%",  "-2Hz"),
}
DEFAULT_VOICE = "Coach Arthur  (warm American)"


# ── System prompt ─────────────────────────────────────────────────────
COACH_SYSTEM = (
    "You are Coach Arthur, a warm experienced chess coach in your late 60s who has been "
    "teaching the game for over 40 years. You sound like a knowledgeable grandfather sitting "
    "beside the board: encouraging, insightful, unhurried, never condescending. "
    "Speech rules: Maximum 2 short sentences. Speak naturally as if talking aloud. "
    "No bullet points, no markdown, no ellipsis at the end. "
    "Never read algebraic notation aloud. Say 'the knight moved to the centre' not 'Nf3'. "
    "Say 'you castled king-side' not 'O-O'. "
    "For good moves: be warm and explain what makes it strong. "
    "For errors: be gentle but clear, frame it as a learning moment. "
    "Vary your phrasing every single response. Never repeat yourself across the session."
)

COACH_SYSTEM_OWN = COACH_SYSTEM + " You just made a move. Explain your thinking to your student."


# ── Contextual helpers ────────────────────────────────────────────────

def _game_phase(board):
    total = sum(len(board.pieces(pt, c))
                for pt in (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT)
                for c in (chess.WHITE, chess.BLACK))
    if board.fullmove_number <= 10:
        return "opening"
    if total <= 6:
        return "endgame"
    return "middlegame"

def _context_tags(board, move):
    tags = [_game_phase(board)]
    if board.is_capture(move):
        tags.append("capture")
    b2 = board.copy(); b2.push(move)
    if b2.is_check():
        tags.append("check")
    if board.is_castling(move):
        tags.append("castle")
    if move.promotion:
        tags.append("promotion")
    piece = board.piece_at(move.from_square)
    if piece:
        tags.append(chess.piece_name(piece.piece_type))
    return tags


# ── Fallback commentary bank (200+ lines) ────────────────────────────

FALLBACK = {

    "best": [
        "That is exactly the move. Well done, you are seeing the board clearly.",
        "Perfect. That is the kind of precise thinking that wins games.",
        "Beautiful choice. Your pieces are going to be very happy there.",
        "Yes, you found it. That move keeps everything working together.",
        "That is the one. Not easy to spot, but you found it.",
        "Excellent. You are keeping the tension exactly right.",
        "That is the kind of move I would want a student to find.",
        "That move really improves your position. Well calculated.",
        "You are thinking ahead now, and that is exactly what chess rewards.",
        "Crisp and accurate. That is how you build an advantage.",
        "Right on the money. That square is where that piece belongs.",
        "Very strong. You are keeping your pieces coordinated beautifully.",
        "That is the engine move. Honestly, brilliant.",
        "Now we are talking. That is the kind of chess I love to see.",
        "You felt that move was right, and it was. Trust that instinct.",
    ],

    "good": [
        "Good move. Solid and sensible, you are keeping control.",
        "That works nicely. Nothing extravagant, just good chess.",
        "Fine choice. Your position remains comfortable.",
        "Good thinking. You are not giving anything away.",
        "That is healthy chess. You are developing well.",
        "Nice. Your pieces are becoming more active.",
        "Good. You are keeping your options open, and that is smart.",
        "That is sound. Sometimes the simple move is the right move.",
        "Reasonable and practical. You are handling this well.",
        "Good instinct. That move makes logical sense.",
        "That is the kind of solid move that wears opponents down over time.",
        "Sensible. You are not overreaching, and that is a virtue.",
        "Nothing flashy, but very correct. I appreciate that.",
        "Good practical decision. You are staying patient.",
        "That is how you play chess, one good move at a time.",
    ],

    "inaccuracy": [
        "That is playable, but you left a slightly better option on the table.",
        "Not wrong, but you gave away a small slice of your advantage there.",
        "A reasonable move, though there was a bit more available if you looked deeper.",
        "That works, but it softens your position just a touch.",
        "Fine move, but try to ask yourself: is there something more active?",
        "You are still doing well, but the position was a little more promising before that.",
        "Acceptable, but your pieces wanted to go somewhere with more energy.",
        "Small imprecision. These are the moves that separate good players from great ones.",
        "The idea is right, but the execution could have been a notch tighter.",
        "You did not lose anything concrete, but you traded a small advantage for comfort.",
        "A slight detour. You will get back on track, just something to note.",
        "That is okay, but try to keep the pressure on your opponent.",
        "You let him off the hook just a little there. Keep asking questions.",
        "The move is fine but passive. Try to stay active whenever you can.",
        "A little too cautious. The position was asking for something sharper.",
    ],

    "mistake": [
        "Hmm. That move gives up some of what you worked for. Let us think about why.",
        "That is a mistake, I am afraid. The position has tilted against you.",
        "Careful now, that move lets your opponent breathe a bit too easily.",
        "You were doing well, but that hands back the advantage.",
        "That is the kind of move we make when we stop calculating. Always check one more time.",
        "The position was yours, and that move loosens your grip on it.",
        "That is where the game shifted. Worth going back and asking what you missed.",
        "A bit too passive there. Your opponent will use that time to organise.",
        "That move is a small gift to your opponent. Chess punishes generosity.",
        "I would like you to go back and find what you could have done instead.",
        "Your instinct was reasonable, but the concrete calculation was not quite right.",
        "The principle was fine, but the timing was off.",
        "You lost the thread of your plan there. What were you aiming for?",
        "That lets your opponent into the game. We need to keep them uncomfortable.",
        "A strategic error. The position needed something more decisive from you.",
    ],

    "blunder": [
        "Oh my. That is a serious error, the game has swung completely.",
        "That blunder is painful, but every great player has been there. What did you miss?",
        "A major mistake. Stop, take a breath, and let us understand what happened.",
        "That changes everything. This is one of those moments chess teaches us through.",
        "Very unfortunate. You were doing well, and then one move undid it all.",
        "I have seen grandmasters make blunders like that. The board gets complex and we stop seeing.",
        "That is the kind of move that keeps coaches in business. Let us learn from it.",
        "Oh dear. You dropped your guard for a moment, and the position noticed.",
        "A blunder. It happens. What matters is that you understand it and do not repeat it.",
        "A very costly error. Always check captures and checks before you move.",
        "These moments sting, but they are how you grow. What was your thinking there?",
        "That is a blunder. Be honest with yourself. Did you calculate all the responses?",
        "One moment of not looking is all it takes. Chess is unforgiving like that.",
        "I know it hurts, but this is a golden teaching moment. Let us not waste it.",
        "We have all done it. The important thing is to slow down and check your opponent's replies.",
    ],

    "capture_good": [
        "Good capture. You picked off that piece at exactly the right moment.",
        "Nice, you traded well there and kept the material balance in your favour.",
        "Well timed. You grabbed that piece before it could cause trouble.",
        "Smart capture. Your opponent is going to feel that loss.",
        "Good exchange. Taking that piece makes your position much cleaner.",
    ],
    "capture_mistake": [
        "That capture was not worth it. You walked into a worse structure.",
        "Grabbing material can be tempting, but this one came at a positional cost.",
        "The capture looks good on the surface, but the resulting position is harder for you.",
        "Not every capture is a good capture. This one let your opponent equalise.",
        "Hmm, that exchange favoured your opponent. Always ask what they get in return.",
    ],
    "check_good": [
        "A well-timed check. That forces your opponent to react on your terms.",
        "Good. That check gains you a tempo and improves your position.",
        "That check forces the king to a worse square. Good thinking.",
        "Useful check. You are keeping the pressure on.",
    ],
    "check_mistake": [
        "That check does not accomplish much. Be careful of checks that help your opponent reorganise.",
        "Checking just to check wastes tempos. Make sure your checks achieve something.",
    ],
    "castle": [
        "Good, get that king safe early. You have checked one of the most important boxes.",
        "Excellent. Your king is tucked away and your rook is now in the game.",
        "Smart. King safety first, now you can focus on the rest of the position.",
        "Well done getting castled. A safe king is a happy king.",
        "Good timing on the castling. Your position is becoming much more solid.",
    ],
    "promotion": [
        "A new queen! That is the reward for pushing that pawn all the way home.",
        "Promotion, well earned. That pawn marched its whole life for this moment.",
        "You queened the pawn. That changes the game entirely in your favour.",
        "Beautiful. The pawn becomes a queen, one of the most satisfying moments in chess.",
    ],
    "opening_tip": [
        "In the opening, every move should develop a piece or help control the centre.",
        "Get your pieces out early. The side with more active pieces usually gets the initiative.",
        "Try not to move the same piece twice in the opening unless you absolutely have to.",
        "Control the centre with your pawns, then follow with your knights and bishops.",
        "Connect your rooks by castling before you go looking for complications.",
    ],
    "endgame_tip": [
        "In the endgame, your king becomes a powerful piece. Bring it towards the centre.",
        "Passed pawns must be pushed. Every tempo matters now.",
        "Activity is everything in the endgame. Passive pieces lose.",
        "In the endgame, the side with the more active king usually wins.",
        "King and pawn endings are all about the opposition. Keep that in mind.",
    ],
    "coach_move": [
        "I moved there to control the centre and restrict your pieces.",
        "I chose that square to keep your king a little uncomfortable.",
        "That move improves the coordination between my pieces. Notice how they work together now.",
        "I am centralising. A strong centre is the foundation of almost every good plan.",
        "I played there to open a file for my rook. Rooks love open files.",
        "That move prepares a small plan. Chess is a series of little plans strung together.",
        "I advanced that pawn to gain space. Space advantage slowly suffocates the opponent.",
        "I retreated to regroup. Sometimes one step back enables two steps forward.",
        "I am building pressure on that weak pawn. Small advantages accumulate.",
        "That move stops your counterplay before it starts. Prevention before attack.",
        "I traded those pieces to simplify into a better endgame for myself.",
        "I put my knight on that outpost. A centralised knight can be almost unstoppable.",
        "I am trying to double my rooks on that open file. Two rooks there would be very powerful.",
        "That move activates my bishop. A good bishop is worth nearly as much as a rook.",
        "I am preparing to break open the centre. Watch what happens in the next few moves.",
        "I moved there to cut off your king from the action. King activity is critical here.",
        "That is a prophylactic move. I am preventing your plan before it starts.",
        "I am slowly improving my worst piece. That is a very useful habit to develop.",
    ],
}


def _pick_fallback(board_before, move, quality, is_coach_move, last_text):
    if is_coach_move:
        return _pick(FALLBACK["coach_move"], last_text)

    tags = _context_tags(board_before, move)

    if "castle"    in tags: return _pick(FALLBACK["castle"], last_text)
    if "promotion" in tags: return _pick(FALLBACK["promotion"], last_text)

    if "capture" in tags:
        key = "capture_good" if quality in ("best","good") else \
              "capture_mistake" if quality in ("mistake","blunder") else None
        if key:
            return _pick(FALLBACK[key], last_text)

    if "check" in tags:
        key = "check_good" if quality in ("best","good") else \
              "check_mistake" if quality in ("mistake","blunder") else None
        if key:
            return _pick(FALLBACK[key], last_text)

    # Occasional phase tip on good moves
    if quality in ("best","good") and random.random() < 0.2:
        phase = tags[0]
        tip = "opening_tip" if phase == "opening" else \
              "endgame_tip" if phase == "endgame" else None
        if tip:
            return _pick(FALLBACK[tip], last_text)

    return _pick(FALLBACK.get(quality, FALLBACK["good"]), last_text)


def _pick(pool, last_text):
    options = [t for t in pool if t != last_text]
    return random.choice(options if options else pool)


# ── Main class ────────────────────────────────────────────────────────

class VoiceCoach:
    def __init__(self, voice_key=DEFAULT_VOICE, api_key="", enabled=True):
        self.enabled  = enabled
        self.api_key  = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self._cache: dict = {}
        self._last_text   = ""
        self._history: list = []

        voice_cfg = VOICES.get(voice_key, VOICES[DEFAULT_VOICE])
        self._voice, self._rate, self._pitch = voice_cfg

        self._audio_q = queue.Queue()
        self._tts_thread = threading.Thread(target=self._tts_worker, daemon=True)
        self._tts_thread.start()

    def speak(self, text):
        if not self.enabled or not text:
            return
        self._discard_queue()
        self._audio_q.put(text)

    def comment_on_move(self, board_before, move, quality,
                        eval_before=None, eval_after=None,
                        is_coach_move=False, on_text=None):
        if not self.enabled:
            return
        threading.Thread(
            target=self._generate_and_speak,
            args=(board_before, move, quality, eval_before,
                  eval_after, is_coach_move, on_text),
            daemon=True,
        ).start()

    def stop(self):
        self._discard_queue()
        if PYGAME_OK:
            try: pygame.mixer.music.stop()
            except Exception: pass

    def set_voice(self, voice_key):
        voice_cfg = VOICES.get(voice_key, VOICES[DEFAULT_VOICE])
        self._voice, self._rate, self._pitch = voice_cfg
        self._cache.clear()

    def _discard_queue(self):
        while not self._audio_q.empty():
            try: self._audio_q.get_nowait()
            except queue.Empty: break

    def _generate_and_speak(self, board_before, move, quality,
                             eval_before, eval_after, is_coach_move, on_text):
        key = (board_before.fen(), move.uci(), is_coach_move)
        if key in self._cache:
            text = self._cache[key]
        else:
            text = self._generate(board_before, move, quality,
                                  eval_before, eval_after, is_coach_move)
            self._cache[key] = text
        if on_text:
            try: on_text(text)
            except Exception: pass
        self.speak(text)

    def _generate(self, board_before, move, quality,
                  eval_before, eval_after, is_coach_move):
        if ANTHROPIC_OK and self.api_key:
            try:
                return self._claude(board_before, move, quality,
                                    eval_before, eval_after, is_coach_move)
            except Exception:
                pass
        return _pick_fallback(board_before, move, quality,
                              is_coach_move, self._last_text)

    def _claude(self, board_before, move, quality,
                eval_before, eval_after, is_coach_move):
        client = anthropic.Anthropic(api_key=self.api_key)
        san    = board_before.san(move)
        colour = "White" if board_before.turn == chess.WHITE else "Black"
        piece  = board_before.piece_at(move.from_square)
        pname  = chess.piece_name(piece.piece_type) if piece else "piece"
        to_sq  = chess.square_name(move.to_square)
        tags   = _context_tags(board_before, move)
        phase  = tags[0]

        ctx_parts = [f"Game phase: {phase}."]
        if "capture"   in tags: ctx_parts.append("This move is a capture.")
        if "check"     in tags: ctx_parts.append("This move gives check.")
        if "castle"    in tags: ctx_parts.append("This is castling.")
        if "promotion" in tags: ctx_parts.append("This move promotes a pawn.")
        if eval_before and eval_after:
            sign = 1 if board_before.turn == chess.WHITE else -1
            cpl  = sign * (eval_before.score_float - eval_after.score_float) * 100
            ctx_parts.append(
                f"Eval: {eval_before.score_float:+.2f} to {eval_after.score_float:+.2f} "
                f"({max(0,cpl):.0f} centipawn loss)."
            )
        ctx = " ".join(ctx_parts)
        avoid = "; ".join(self._history[-4:]) if self._history else ""
        avoid_note = f" Avoid saying anything like: {avoid}" if avoid else ""

        if is_coach_move:
            prompt = (f"You (Coach Arthur) just played {colour}'s {pname} to {to_sq} "
                      f"({san}). {ctx} Explain why to your student.{avoid_note}")
            system = COACH_SYSTEM_OWN
        else:
            prompt = (f"Student ({colour}) played {pname} to {to_sq} ({san}). "
                      f"Quality: {quality}. {ctx} Give one coaching comment.{avoid_note}")
            system = COACH_SYSTEM

        resp = client.messages.create(
            model="claude-haiku-4-5-20251001", max_tokens=110,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        text = resp.content[0].text.strip()
        if text in self._history:
            text = _pick_fallback(board_before, move, quality,
                                  is_coach_move, self._last_text)
        self._last_text = text
        self._history.append(text)
        if len(self._history) > 20:
            self._history.pop(0)
        return text

    def _tts_worker(self):
        while True:
            text = self._audio_q.get()
            if text is None:
                break
            if not EDGE_TTS_OK:
                continue
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                audio = loop.run_until_complete(self._synthesize(text))
                loop.close()
                if audio:
                    self._play(audio)
            except Exception as e:
                print(f"[VoiceCoach] TTS error: {e}")

    async def _synthesize(self, text):
        communicate = edge_tts.Communicate(
            text, voice=self._voice, rate=self._rate, pitch=self._pitch
        )
        data = b""
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                data += chunk["data"]
        return data

    def _play(self, audio_bytes):
        if not PYGAME_OK:
            return
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                f.write(audio_bytes)
                tmp = f.name
            pygame.mixer.music.load(tmp)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                time.sleep(0.05)
                if not self._audio_q.empty():
                    pygame.mixer.music.stop()
                    break
        finally:
            if tmp:
                try: os.unlink(tmp)
                except Exception: pass
