"""Captura de áudio resiliente, detector silábico PT-BR e suporte offline ao Vosk."""

from __future__ import annotations

import array
import json
import math
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

from PyQt5.QtCore import QThread, pyqtSignal

SAMPLE_RATE = 16000
CHUNK_FRAMES = 1024  # ~64 ms por bloco
CHUNK_BYTES = CHUNK_FRAMES * 2  # int16 mono

BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"
DEFAULT_VOSK_MODEL_DIR = MODELS_DIR / "vosk-model-pt"
VOSK_SMALL_PT_URL = "https://alphacephei.com/vosk/models/vosk-model-small-pt-0.3.zip"


def get_writable_models_dir() -> Path:
    """Retorna pasta gravável para modelos Vosk (local no dev, AppData/.local quando instalado)."""
    if not getattr(sys, "frozen", False) and os.access(BASE_DIR, os.W_OK):
        return BASE_DIR / "models"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        return base / "TeleprompterLegenda" / "models"
    xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return xdg_data / "teleprompter-legenda" / "models"


def _is_valid_vosk_dir(path: Path) -> bool:
    """Verifica se uma pasta contém os arquivos esperados de um modelo Vosk."""
    if not path.is_dir():
        return False
    return (
        (path / "final.mdl").exists()
        or (path / "conf").exists()
        or (path / "am" / "final.mdl").exists()
    )


def find_vosk_model_dir() -> Optional[Path]:
    """Procura um modelo Vosk PT-BR instalado localmente."""
    writable_dir = get_writable_models_dir()
    candidates: list[Path] = [
        DEFAULT_VOSK_MODEL_DIR,
        writable_dir / "vosk-model-pt",
    ]
    roots: list[Path] = []
    for root in (MODELS_DIR, writable_dir, Path.home() / ".cache" / "vosk"):
        if root not in roots:
            roots.append(root)
    for root in roots:
        if root.exists():
            for child in sorted(root.iterdir()):
                if child.is_dir() and "vosk-model" in child.name.lower() and "pt" in child.name.lower():
                    if child not in candidates:
                        candidates.append(child)

    for path in candidates:
        if _is_valid_vosk_dir(path):
            return path
        # Alguns zips extraem com subpasta interna única
        if path.exists() and path.is_dir():
            for sub in path.iterdir():
                if _is_valid_vosk_dir(sub):
                    return sub
    return None


def is_vosk_ready() -> tuple[bool, str]:
    """Verifica se o módulo vosk e o modelo PT-BR estão disponíveis."""
    try:
        import vosk  # noqa: F401
    except ImportError:
        return False, "Pacote 'vosk' não instalado (use Modo Ritmo da Voz ou instale em 1 clique)."

    model_dir = find_vosk_model_dir()
    if model_dir is None:
        return False, "Modelo PT-BR do Vosk ainda não baixado (~31 MB)."

    return True, f"Vosk PT-BR pronto ({model_dir.name})"


def install_vosk_ptbr(
    progress_callback: Optional[Callable[[int, str], None]] = None,
) -> tuple[bool, str]:
    """Instala a biblioteca vosk e baixa o modelo compacto PT-BR (~31 MB)."""

    def report(pct: int, msg: str) -> None:
        if progress_callback is not None:
            progress_callback(pct, msg)

    try:
        report(5, "Verificando instalação do pacote vosk...")
        try:
            import vosk  # noqa: F401
        except ImportError:
            if getattr(sys, "frozen", False):
                return False, "Pacote 'vosk' não incluído neste executável."
            report(12, "Instalando pacote 'vosk' via pip...")
            in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
            cmd = [sys.executable, "-m", "pip", "install", "--quiet", "vosk"]
            if not in_venv:
                cmd.insert(4, "--user")
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or "erro desconhecido").strip()
                return False, f"Falha ao instalar vosk: {err[:200]}"

        existing = find_vosk_model_dir()
        if existing is not None:
            report(100, f"Modelo já disponível em {existing}")
            return True, f"Vosk PT-BR pronto ({existing.name})"

        target_models_dir = get_writable_models_dir()
        target_model_dir = target_models_dir / "vosk-model-pt"
        target_models_dir.mkdir(parents=True, exist_ok=True)
        zip_path = target_models_dir / "vosk-model-small-pt-0.3.zip"

        report(25, "Baixando modelo PT-BR (~31 MB)...")

        def _reporthook(blocks: int, block_size: int, total_size: int) -> None:
            if total_size > 0:
                frac = min(1.0, (blocks * block_size) / total_size)
                report(25 + int(frac * 55), f"Baixando modelo PT-BR ({int(frac * 100)}%)...")

        urllib.request.urlretrieve(VOSK_SMALL_PT_URL, str(zip_path), _reporthook)

        report(82, "Extraindo arquivos do modelo PT-BR...")
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(target_models_dir)

        if zip_path.exists():
            zip_path.unlink()

        extracted = target_models_dir / "vosk-model-small-pt-0.3"
        if extracted.exists():
            if not target_model_dir.exists():
                extracted.rename(target_model_dir)
            else:
                shutil.rmtree(extracted, ignore_errors=True)

        model_dir = find_vosk_model_dir()
        if model_dir is None:
            return False, "Download concluído, mas a pasta do modelo não foi localizada."

        report(100, "Vosk PT-BR instalado e pronto para uso!")
        return True, f"Vosk PT-BR pronto ({model_dir.name})"
    except Exception as exc:
        return False, f"Erro na instalação do Vosk: {exc}"


class SyllableVoiceDetector:
    """Detector de atividade de voz e pulsos silábicos sem dependências externas."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, chunk_frames: int = CHUNK_FRAMES) -> None:
        self.sample_rate = sample_rate
        self.chunk_frames = chunk_frames
        self.chunk_seconds = chunk_frames / float(sample_rate)
        self.noise_floor: float = 0.008
        self.env_fast: float = 0.0
        self.env_slow: float = 0.0
        self.prev_env_fast: float = 0.0
        self.silence_seconds: float = 0.0
        self.last_peak_time: float = -10.0
        self.elapsed_time: float = 0.0
        self.continuous_syllables_without_pause: float = 0.0
        self.improv_tolerance: float = 0.50  # 0.0 (rígido) .. 1.0 (muito tolerante a cacos)
        self.sensitivity: float = 1.0
        self.noise_suppression_level: int = 1  # 0=Desligado, 1=Ventilador (Moderado), 2=Forte
        self._hp_prev_x: float = 0.0
        self._hp_prev_y: float = 0.0
        self._stationary_frames: int = 0

    def reset(self) -> None:
        self.env_fast = 0.0
        self.env_slow = 0.0
        self.prev_env_fast = 0.0
        self.silence_seconds = 0.0
        self.continuous_syllables_without_pause = 0.0
        self._hp_prev_x = 0.0
        self._hp_prev_y = 0.0
        self._stationary_frames = 0

    def calibrate_noise_now(self) -> float:
        """Fixa o piso de ruído com base no envelope estacionário atual do ambiente."""
        measured = max(self.env_slow, self.noise_floor)
        self.noise_floor = max(0.004, min(0.12, measured))
        self._stationary_frames = 0
        return self.noise_floor

    def filter_pcm_chunk(self, pcm_bytes: bytes) -> tuple[bytes, float, float]:
        """Aplica filtro passa-altas anti-vento (IIR) e gate suave para o STT."""
        if len(pcm_bytes) < 4:
            return pcm_bytes, 0.0, 0.0

        usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
        if usable_len < 4:
            return pcm_bytes, 0.0, 0.0

        if self.noise_suppression_level <= 0:
            rms, zcr = self.compute_rms_and_zcr(pcm_bytes[:usable_len])
            return pcm_bytes[:usable_len], rms, zcr

        samples = array.array("h")
        samples.frombytes(pcm_bytes[:usable_len])
        n = len(samples)
        if n == 0:
            return pcm_bytes, 0.0, 0.0

        # Corta subgraves de vento de ventilador (~120 Hz no nível 1, ~170 Hz no nível 2)
        alpha = 0.954 if self.noise_suppression_level == 1 else 0.935
        filtered = array.array("h")
        sum_sq = 0.0
        crossings = 0
        prev_y = 0.0

        for idx, s in enumerate(samples):
            x = float(s)
            y = alpha * (self._hp_prev_y + x - self._hp_prev_x)
            self._hp_prev_x = x
            self._hp_prev_y = y

            if y > 32767.0:
                y_clamped = 32767.0
            elif y < -32768.0:
                y_clamped = -32768.0
            else:
                y_clamped = y

            norm = y_clamped / 32768.0
            sum_sq += norm * norm
            if idx > 0 and ((y_clamped >= 0.0 > prev_y) or (y_clamped < 0.0 <= prev_y)):
                crossings += 1
            prev_y = y_clamped
            filtered.append(int(round(y_clamped)))

        rms = math.sqrt(sum_sq / n)
        zcr = crossings / float(n)

        # Gate suave somente quando o bloco está próximo do piso de ruído, preservando ataques da voz
        if rms < self.noise_floor * 1.35:
            gain = 0.38 if self.noise_suppression_level == 1 else 0.22
            gated = array.array("h", (max(-32768, min(32767, int(round(v * gain)))) for v in filtered))
            return gated.tobytes(), rms, zcr

        return filtered.tobytes(), rms, zcr

    @staticmethod
    def compute_rms_and_zcr(pcm_bytes: bytes) -> tuple[float, float]:
        """Calcula RMS normalizado (0..1) e taxa de cruzamento por zero."""
        if len(pcm_bytes) < 4:
            return 0.0, 0.0
        samples = array.array("h")
        samples.frombytes(pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 2)])
        n = len(samples)
        if n == 0:
            return 0.0, 0.0

        sum_sq = 0.0
        crossings = 0
        prev = samples[0]
        for s in samples:
            norm = s / 32768.0
            sum_sq += norm * norm
            if (s >= 0 > prev) or (s < 0 <= prev):
                crossings += 1
            prev = s

        rms = math.sqrt(sum_sq / n)
        zcr = crossings / float(n)
        return rms, zcr

    def process_chunk(self, pcm_bytes: bytes) -> dict:
        """Analisa um bloco PCM de 64ms com supressão de ruído e retorna métricas de voz."""
        self.elapsed_time += self.chunk_seconds
        cleaned_pcm, rms, zcr = self.filter_pcm_chunk(pcm_bytes)

        self.prev_env_fast = self.env_fast
        self.env_fast = (0.55 * rms) + (0.45 * self.env_fast)
        self.env_slow = (0.15 * rms) + (0.85 * self.env_slow)

        # Detecta ruído contínuo/estacionário (ex.: ventilador constante) sem confundir com fala modulada
        is_stationary = abs(self.env_fast - self.env_slow) < (0.18 * max(self.env_slow, 0.005))
        if is_stationary and rms > 0.003:
            self._stationary_frames += 1
        else:
            self._stationary_frames = 0

        # Atualiza piso de ruído em momentos calmos ou após ~384ms de som estacionário contínuo
        if rms < self.noise_floor * 1.9:
            self.noise_floor = (0.94 * self.noise_floor) + (0.06 * rms)
            self.noise_floor = max(0.002, min(self.noise_floor, 0.12))
        elif self.noise_suppression_level > 0 and self._stationary_frames >= 6:
            self.noise_floor = (0.90 * self.noise_floor) + (0.10 * rms)
            self.noise_floor = max(0.002, min(self.noise_floor, 0.12))

        sens = max(0.4, self.sensitivity)
        threshold = max(0.011 / sens, self.noise_floor * (2.3 / max(0.5, self.sensitivity)))
        zcr_ok = 0.008 <= zcr <= 0.46
        # Gatilho duplo: energia absoluta acima do limiar OU modulação vocálica clara sobre o piso de ruído
        vocal_modulation = (
            rms > (self.noise_floor * 1.25)
            and self.env_fast > (self.env_slow * 1.16)
            and rms > 0.009
        )
        is_speech = zcr_ok and (rms > threshold or vocal_modulation)

        syllable_delta = 0.0
        is_silence_pause = False

        if is_speech:
            self.silence_seconds = 0.0
            # Cadência contínua equilibrada para fala fluida (~4,4 sílabas/seg)
            base_rate = 4.4 * self.chunk_seconds
            peak_bonus = 0.0

            # Pulso vocálico silábico quando energia sobe acima da média local
            if (
                self.env_fast > (self.env_slow * 1.18)
                and self.env_fast > self.prev_env_fast
                and (self.elapsed_time - self.last_peak_time) >= 0.15
            ):
                self.last_peak_time = self.elapsed_time
                peak_bonus = 0.35

            raw_delta = base_rate + peak_bonus
            self.continuous_syllables_without_pause += raw_delta

            # Amortecedor de cacos / improviso longo sem pausa respiratória
            clause_budget = 10.0 + ((1.0 - self.improv_tolerance) * 14.0)
            if self.improv_tolerance > 0.05 and self.continuous_syllables_without_pause > clause_budget:
                excess = self.continuous_syllables_without_pause - clause_budget
                damp = max(0.32, 1.0 - (excess * 0.04 * (0.4 + self.improv_tolerance)))
                raw_delta *= damp

            syllable_delta = raw_delta
        else:
            self.silence_seconds += self.chunk_seconds
            if self.silence_seconds >= 0.24:
                is_silence_pause = True
                self.continuous_syllables_without_pause = 0.0

        # Nível visual suavizado para o VU meter (0.0 .. 1.0)
        visual_level = min(1.0, (rms / max(threshold * 4.0, 0.06)))

        return {
            "rms": rms,
            "zcr": zcr,
            "visual_level": visual_level,
            "is_speech": is_speech,
            "syllable_delta": syllable_delta,
            "is_silence_pause": is_silence_pause,
            "cleaned_pcm": cleaned_pcm,
            "noise_floor": self.noise_floor,
        }


class AudioCaptureThread(QThread):
    """Thread de captura de áudio com PyAudio/parecord/arecord e STT Vosk opcional."""

    voice_telemetry = pyqtSignal(float, bool, float, bool)  # level, is_speech, syl_delta, is_pause
    spoken_tokens_ready = pyqtSignal(list, bool)  # tokens, is_final
    status_changed = pyqtSignal(str, bool)  # mensagem, is_error_or_unavailable

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.detector = SyllableVoiceDetector()
        self._running = False
        self._paused = False
        self._mode = "syllable"  # "syllable" | "hybrid" | "manual"
        self._vosk_model = None
        self._vosk_rec = None
        self._vosk_init_attempted = False

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        if mode == "hybrid":
            self._vosk_init_attempted = False

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self.detector.reset()

    def set_improv_tolerance(self, tolerance: float) -> None:
        self.detector.improv_tolerance = max(0.0, min(1.0, tolerance))

    def set_sensitivity(self, sensitivity: float) -> None:
        self.detector.sensitivity = max(0.4, min(2.0, sensitivity))

    def set_noise_suppression_level(self, level: int) -> None:
        self.detector.noise_suppression_level = max(0, min(2, int(level)))
        self.detector.reset()

    def calibrate_noise(self) -> float:
        return self.detector.calibrate_noise_now()

    def stop_capture(self) -> None:
        self._running = False
        self.wait(1500)

    def _init_vosk_if_needed(self) -> None:
        if self._mode != "hybrid":
            return
        if self._vosk_rec is not None:
            return
        self._vosk_init_attempted = True
        ready, msg = is_vosk_ready()
        if not ready:
            self.status_changed.emit(msg, True)
            return
        try:
            from vosk import KaldiRecognizer, Model, SetLogLevel

            SetLogLevel(-1)
            model_dir = find_vosk_model_dir()
            if model_dir is None:
                return
            self._vosk_model = Model(str(model_dir))
            self._vosk_rec = KaldiRecognizer(self._vosk_model, SAMPLE_RATE)
            self._vosk_rec.SetWords(False)
            self.status_changed.emit(f"Modo Híbrido IA ativo ({model_dir.name})", False)
        except Exception as exc:
            self._vosk_rec = None
            self.status_changed.emit(f"Vosk indisponível ({exc}); usando Ritmo da Voz", True)

    def _open_pyaudio_stream(self):
        import pyaudio

        pa = pyaudio.PyAudio()
        try:
            stream = pa.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=SAMPLE_RATE,
                input=True,
                frames_per_buffer=CHUNK_FRAMES,
            )
            return pa, stream
        except Exception:
            pa.terminate()
            raise

    def _open_cli_recorder(self) -> Optional[tuple[subprocess.Popen, str]]:
        commands: list[tuple[str, list[str]]] = []
        if shutil.which("parecord"):
            commands.append(
                (
                    "parecord",
                    ["parecord", "--raw", "--format=s16le", f"--rate={SAMPLE_RATE}", "--channels=1"],
                )
            )
        if shutil.which("arecord"):
            commands.append(
                (
                    "arecord",
                    ["arecord", "-q", "-f", "S16_LE", "-r", str(SAMPLE_RATE), "-c", "1", "-t", "raw"],
                )
            )

        for name, cmd in commands:
            proc = None
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=CHUNK_BYTES,
                )
                time.sleep(0.15)
                if proc.poll() is None and proc.stdout is not None:
                    return proc, name
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=1)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()
            except Exception:
                if proc is not None:
                    try:
                        proc.kill()
                        proc.wait(timeout=1)
                    except Exception:
                        pass
                    for pipe in (proc.stdout, proc.stderr):
                        if pipe is not None:
                            try:
                                pipe.close()
                            except Exception:
                                pass
                continue
        return None

    def _handle_pcm(self, pcm_bytes: bytes, last_partial_emit: list[float]) -> None:
        if self._mode == "hybrid" and not self._vosk_init_attempted:
            self._init_vosk_if_needed()

        if self._paused:
            self.voice_telemetry.emit(0.0, False, 0.0, False)
            return

        info = self.detector.process_chunk(pcm_bytes)
        self.voice_telemetry.emit(
            info["visual_level"],
            info["is_speech"],
            info["syllable_delta"],
            info["is_silence_pause"],
        )

        if self._mode == "hybrid":
            if self._vosk_rec is None:
                self._init_vosk_if_needed()
            if self._vosk_rec is not None:
                try:
                    cleaned_pcm = info.get("cleaned_pcm", pcm_bytes)
                    if self._vosk_rec.AcceptWaveform(cleaned_pcm):
                        res = json.loads(self._vosk_rec.Result() or "{}")
                        text = (res.get("text") or "").strip()
                        if text:
                            self.spoken_tokens_ready.emit(text.split(), True)
                    else:
                        now = time.monotonic()
                        if (now - last_partial_emit[0]) >= 0.06:
                            last_partial_emit[0] = now
                            pres = json.loads(self._vosk_rec.PartialResult() or "{}")
                            ptext = (pres.get("partial") or "").strip()
                            if ptext:
                                self.spoken_tokens_ready.emit(ptext.split(), False)
                except Exception:
                    pass

    def run(self) -> None:
        self._running = True
        pa = None
        stream = None
        cli_proc: Optional[subprocess.Popen] = None
        last_partial_emit = [0.0]

        try:
            try:
                pa, stream = self._open_pyaudio_stream()
                self.status_changed.emit("Microfone ativo (PyAudio)", False)
            except Exception:
                cli_res = self._open_cli_recorder()
                if cli_res is not None:
                    cli_proc, backend_name = cli_res
                    self.status_changed.emit(f"Microfone ativo ({backend_name})", False)
                else:
                    self.status_changed.emit(
                        "Microfone indisponível no sandbox / Modo Simulação", True
                    )
                    while self._running:
                        self.msleep(150)
                    return

            if self._mode == "hybrid":
                self._init_vosk_if_needed()

            if stream is not None:
                while self._running:
                    try:
                        data = stream.read(CHUNK_FRAMES, exception_on_overflow=False)
                        if data:
                            self._handle_pcm(data, last_partial_emit)
                    except Exception:
                        self.msleep(50)
            elif cli_proc is not None and cli_proc.stdout is not None:
                while self._running:
                    if cli_proc.poll() is not None:
                        self.status_changed.emit(
                            "Microfone desconectado / Modo Simulação", True
                        )
                        break
                    data = cli_proc.stdout.read(CHUNK_BYTES)
                    if not data:
                        self.msleep(30)
                        continue
                    self._handle_pcm(data, last_partial_emit)
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass
            if cli_proc is not None:
                try:
                    cli_proc.terminate()
                    cli_proc.wait(timeout=1)
                except Exception:
                    try:
                        cli_proc.kill()
                    except Exception:
                        pass
                for pipe in (cli_proc.stdout, cli_proc.stderr):
                    if pipe is not None:
                        try:
                            pipe.close()
                        except Exception:
                            pass
