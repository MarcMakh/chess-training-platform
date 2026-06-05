"""
sound_engine.py — Realistic chess piece sound synthesis.

Generates wooden board sounds procedurally using numpy — no audio files needed.
All sounds are synthesised on first import and cached in memory as pygame Sound objects.

Sounds modelled:
  move()    — light piece placement on wood (pawn/minor piece)
  capture() — heavier impact with resonance (piece taken off board)
  check()   — two-tone alert (like chess.com's check sound)
  castle()  — sliding rook sound + king placement
  promote() — celebratory ascending tones
  game_end()— three descending tones (game over)

Falls back to winsound.Beep() if pygame/numpy not available.
"""

import threading
import os
import sys

# ── Dependency check ──────────────────────────────────────────────────
try:
    import numpy as np
    NUMPY_OK = True
except ImportError:
    NUMPY_OK = False

try:
    import pygame
    pygame.mixer.pre_init(frequency=44100, size=-16, channels=2, buffer=256)
    if not pygame.mixer.get_init():
        pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=256)
    PYGAME_OK = True
except Exception:
    PYGAME_OK = False

try:
    import winsound as _ws
    WINSOUND_OK = True
except ImportError:
    WINSOUND_OK = False

SAMPLE_RATE = 44100
_cache: dict = {}          # name -> pygame.Sound
_lock         = threading.Lock()
_initialized  = False


# ══════════════════════════════════════════════════════════════════════
# SOUND SYNTHESIS
# ══════════════════════════════════════════════════════════════════════

def _make_array(duration: float) -> np.ndarray:
    return np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)


def _to_sound(wave: np.ndarray, volume: float = 0.7) -> "pygame.Sound":
    """Convert a float64 waveform [-1,1] to a pygame.Sound object."""
    wave  = np.clip(wave * volume, -1.0, 1.0)
    pcm   = (wave * 32767).astype(np.int16)
    stereo = np.ascontiguousarray(np.column_stack([pcm, pcm]))
    return pygame.sndarray.make_sound(stereo)


def _env(t: np.ndarray, attack: float = 0.002, decay: float = 20.0) -> np.ndarray:
    """Exponential decay envelope with a tiny linear attack to avoid click."""
    env = np.exp(-decay * t)
    n_attack = int(attack * SAMPLE_RATE)
    if n_attack > 0 and n_attack < len(t):
        env[:n_attack] *= np.linspace(0, 1, n_attack)
    return env


def _bandlimit(signal: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Simple FFT bandpass filter."""
    spectrum = np.fft.rfft(signal)
    freqs    = np.fft.rfftfreq(len(signal), 1 / SAMPLE_RATE)
    mask     = (freqs >= lo) & (freqs <= hi)
    spectrum[~mask] *= 0.0
    return np.fft.irfft(spectrum, len(signal))


def _synth_move() -> np.ndarray:
    """
    Light piece placement on wood.
    Short transient (impact noise) + woody fundamental + fast decay.
    Like a pawn or knight quietly placed on the board.
    """
    dur  = 0.11
    t    = _make_array(dur)
    env1 = _env(t, attack=0.001, decay=28.0)
    env2 = _env(t, attack=0.001, decay=14.0)

    # Impact click (filtered noise)
    noise  = np.random.default_rng(42).standard_normal(len(t))
    impact = _bandlimit(noise, 400, 3500) * env1 * 0.4

    # Woody body resonance (~200 Hz fundamental for light wood)
    body   = np.sin(2 * np.pi * 210 * t) * env2 * 0.35
    body  += np.sin(2 * np.pi * 420 * t) * env2 * 0.15

    # Very brief high-frequency tap
    tap_env = np.exp(-80 * t)
    tap     = np.sin(2 * np.pi * 1800 * t) * tap_env * 0.2

    return impact + body + tap


def _synth_capture() -> np.ndarray:
    """
    Heavier impact — piece taken off the board.
    More resonance, lower fundamental, slightly longer decay.
    """
    dur  = 0.18
    t    = _make_array(dur)
    env1 = _env(t, attack=0.001, decay=18.0)
    env2 = _env(t, attack=0.001, decay=9.0)

    noise   = np.random.default_rng(99).standard_normal(len(t))
    impact  = _bandlimit(noise, 250, 2800) * env1 * 0.5

    # Lower, heavier body resonance
    body    = np.sin(2 * np.pi * 140 * t) * env2 * 0.45
    body   += np.sin(2 * np.pi * 280 * t) * env2 * 0.20
    body   += np.sin(2 * np.pi * 560 * t) * env2 * 0.10

    tap_env = np.exp(-60 * t)
    tap     = np.sin(2 * np.pi * 1200 * t) * tap_env * 0.15

    return impact + body + tap


def _synth_check() -> np.ndarray:
    """
    Two-tone alert. Quick high note then a slightly lower one — tension.
    Matches chess.com's distinctive check sound.
    """
    dur1, dur2, gap = 0.07, 0.09, 0.04
    total = dur1 + gap + dur2
    t     = _make_array(total)
    wave  = np.zeros(len(t))

    n1 = int(dur1 * SAMPLE_RATE)
    n2 = int((dur1 + gap) * SAMPLE_RATE)

    # First note — bright ping
    t1   = t[:n1]
    env1 = _env(t1, decay=35.0)
    wave[:n1] += np.sin(2 * np.pi * 880 * t1) * env1 * 0.55
    wave[:n1] += np.sin(2 * np.pi * 1760 * t1) * env1 * 0.20

    # Second note — slightly lower
    t2   = t[n2:n2 + int(dur2 * SAMPLE_RATE)]
    if len(t2) > 0:
        env2 = _env(t2, decay=25.0)
        wave[n2:n2+len(t2)] += np.sin(2 * np.pi * 740 * t2) * env2 * 0.55
        wave[n2:n2+len(t2)] += np.sin(2 * np.pi * 1480 * t2) * env2 * 0.20

    return wave


def _synth_castle() -> np.ndarray:
    """
    Sliding rook sound followed by a king placement thud.
    Slight rumble + two-piece effect.
    """
    dur  = 0.22
    t    = _make_array(dur)
    wave = np.zeros(len(t))

    # Slide: filtered noise sweep
    n_slide = int(0.10 * SAMPLE_RATE)
    slide_t = t[:n_slide]
    noise   = np.random.default_rng(7).standard_normal(n_slide)
    slide   = _bandlimit(noise, 100, 600)
    slide  *= np.linspace(0.3, 0.05, n_slide)   # fade out
    wave[:n_slide] += slide * 0.4

    # Thud at the end (king placed)
    n_thud = int(0.12 * SAMPLE_RATE)
    thud_t = t[n_thud:]
    env_t  = _env(thud_t, decay=22.0)
    thud   = np.sin(2 * np.pi * 190 * thud_t) * env_t * 0.45
    thud  += np.sin(2 * np.pi * 380 * thud_t) * env_t * 0.20
    noise2 = np.random.default_rng(13).standard_normal(len(thud_t))
    imp2   = _bandlimit(noise2, 350, 3000) * _env(thud_t, decay=30.0) * 0.30
    wave[n_thud:n_thud+len(thud_t)] += thud + imp2

    return wave


def _synth_promote() -> np.ndarray:
    """
    Short ascending musical phrase — celebratory.
    """
    freqs    = [523.25, 659.25, 783.99, 1046.5]  # C5 E5 G5 C6
    note_dur = 0.09
    gap      = 0.03
    total    = len(freqs) * (note_dur + gap)
    t_full   = _make_array(total)
    wave     = np.zeros(len(t_full))

    for i, f in enumerate(freqs):
        start = int(i * (note_dur + gap) * SAMPLE_RATE)
        end   = start + int(note_dur * SAMPLE_RATE)
        if end > len(wave): end = len(wave)
        t_note = t_full[:end-start]
        env    = _env(t_note, decay=30.0)
        wave[start:end] += np.sin(2 * np.pi * f * t_note) * env * 0.45
        wave[start:end] += np.sin(2 * np.pi * f * 2 * t_note) * env * 0.15

    return wave


def _synth_game_end() -> np.ndarray:
    """
    Three descending tones — game over.
    """
    freqs    = [783.99, 659.25, 523.25]  # G5 E5 C5 (descending)
    note_dur = 0.14
    gap      = 0.04
    total    = len(freqs) * (note_dur + gap)
    t_full   = _make_array(total)
    wave     = np.zeros(len(t_full))

    for i, f in enumerate(freqs):
        start = int(i * (note_dur + gap) * SAMPLE_RATE)
        end   = start + int(note_dur * SAMPLE_RATE)
        if end > len(wave): end = len(wave)
        t_note = t_full[:end-start]
        env    = _env(t_note, decay=18.0)
        wave[start:end] += np.sin(2 * np.pi * f * t_note) * env * 0.45
        wave[start:end] += np.sin(2 * np.pi * f * 2 * t_note) * env * 0.15

    return wave


# ══════════════════════════════════════════════════════════════════════
# INITIALISATION
# ══════════════════════════════════════════════════════════════════════

def _init():
    global _initialized
    with _lock:
        if _initialized:
            return
        if not (NUMPY_OK and PYGAME_OK):
            _initialized = True
            return
        try:
            _cache["move"]     = _to_sound(_synth_move(),     volume=0.72)
            _cache["capture"]  = _to_sound(_synth_capture(),  volume=0.80)
            _cache["check"]    = _to_sound(_synth_check(),    volume=0.75)
            _cache["castle"]   = _to_sound(_synth_castle(),   volume=0.95)
            _cache["promote"]  = _to_sound(_synth_promote(),  volume=0.65)
            _cache["game_end"] = _to_sound(_synth_game_end(), volume=0.60)
        except Exception as e:
            print(f"[sound_engine] init failed: {e}")
        _initialized = True


def _play(name: str):
    """Play a named sound non-blocking. Falls back to winsound if needed."""
    if not _initialized:
        _init()
    sound = _cache.get(name)
    if sound:
        try:
            sound.play()
            return
        except Exception:
            pass
    # Winsound fallback
    if WINSOUND_OK:
        beeps = {
            "move":     (880, 55),
            "capture":  (440, 80),
            "check":    (660, 100),
            "castle":   (740, 90),
            "promote":  (1047, 120),
            "game_end": (523, 150),
        }
        freq, dur = beeps.get(name, (880, 60))
        threading.Thread(target=lambda: _ws.Beep(freq, dur), daemon=True).start()


# ══════════════════════════════════════════════════════════════════════
# PUBLIC API
# ══════════════════════════════════════════════════════════════════════

def init():
    """Pre-initialise all sounds. Call once at startup for instant first-play."""
    threading.Thread(target=_init, daemon=True).start()


def sound_move():    _play("move")
def sound_capture(): _play("capture")
def sound_check():   _play("check")
def sound_castle():  _play("castle")
def sound_promote(): _play("promote")
def sound_end():     _play("game_end")
