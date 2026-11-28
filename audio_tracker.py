"""Captura de áudio resiliente, detector silábico PT-BR e suporte offline ao Vosk."""

from __future__ import annotations

import array
import importlib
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


def get_private_pylib_dir() -> Path:
    """Pasta privada do app para instalar o pacote vosk sem mexer no Python do sistema."""
    override = os.environ.get("TELEPROMPTER_PYLIB_DIR")
    if override:
        return Path(override)
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        return base / "TeleprompterLegenda" / "pylib"
    xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return xdg_data / "teleprompter-legenda" / "pylib"


def _ensure_private_pylib_on_path() -> None:
    """Garante que a pasta privada de bibliotecas está no sys.path."""
    pylib = get_private_pylib_dir()
    if pylib.is_dir() and str(pylib) not in sys.path:
        sys.path.insert(0, str(pylib))
        importlib.invalidate_caches()


def _try_import_vosk() -> tuple[bool, Optional[str]]:
    _ensure_private_pylib_on_path()
    try:
        import vosk  # noqa: F401

        return True, None
    except Exception as exc:  # ImportError ou falha ao carregar libvosk
        return False, f"{type(exc).__name__}: {exc}"


_ensure_private_pylib_on_path()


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
    ok, _err = _try_import_vosk()
    if not ok:
        return False, "Pacote 'vosk' não instalado (use Modo Ritmo da Voz ou instale em 1 clique)."

    model_dir = find_vosk_model_dir()
    if model_dir is None:
        return False, "Modelo PT-BR do Vosk ainda não baixado (~31 MB)."

    return True, f"Vosk PT-BR pronto ({model_dir.name})"


def _install_vosk_package(report: Callable[[int, str], None]) -> tuple[bool, str]:
    """Instala o pacote vosk numa pasta privada (funciona mesmo com PEP 668 no Ubuntu/Debian)."""
    ok, err = _try_import_vosk()
    if ok:
        return True, "vosk já disponível"

    if getattr(sys, "frozen", False):
        return False, f"Falha ao carregar o vosk embutido no executável: {err}"

    pip_check = subprocess.run(
        [sys.executable, "-m", "pip", "--version"], capture_output=True, text=True
    )
    if pip_check.returncode != 0:
        return False, (
            "pip não encontrado. No Linux rode: sudo apt install python3-pip "
            "e clique em 'Baixar Voz PT-BR' de novo."
        )

    pylib = get_private_pylib_dir()
    pylib.mkdir(parents=True, exist_ok=True)
    report(12, "Instalando pacote 'vosk' (pode levar 1 minuto)...")
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--quiet",
        "--disable-pip-version-check",
        "--upgrade",
        "--target",
        str(pylib),
        "vosk",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return False, "Tempo esgotado ao instalar o vosk (verifique a internet)."
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "erro desconhecido").strip()[-400:]
        return False, f"Falha ao instalar vosk: {tail}"

    importlib.invalidate_caches()
    ok, err = _try_import_vosk()
    if not ok:
        return False, f"vosk instalado, mas não carregou: {err}"
    return True, "vosk instalado"


def _download_file(url: str, dest: Path, report: Callable[[int, str], None]) -> None:
    """Baixa com timeout em arquivo .part e só renomeia quando completo."""
    part = dest.with_name(dest.name + ".part")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "teleprompter-legenda"})
        with urllib.request.urlopen(req, timeout=30) as resp, open(part, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if total > 0:
                    frac = min(1.0, done / total)
                    report(25 + int(frac * 55), f"Baixando modelo PT-BR ({int(frac * 100)}%)...")
        if total > 0 and done < total:
            raise IOError(f"download incompleto ({done}/{total} bytes)")
        part.replace(dest)
    finally:
        if part.exists():
            try:
                part.unlink()
            except OSError:
                pass


def install_vosk_ptbr(
    progress_callback: Optional[Callable[[int, str], None]] = None,
) -> tuple[bool, str]:
    """Instala a biblioteca vosk e baixa o modelo compacto PT-BR (~31 MB)."""

    def report(pct: int, msg: str) -> None:
        if progress_callback is not None:
            progress_callback(pct, msg)

    try:
        report(5, "Verificando instalação do pacote vosk...")
        ok, msg = _install_vosk_package(report)
        if not ok:
            return False, msg

        existing = find_vosk_model_dir()
        if existing is not None:
            report(100, f"Modelo já disponível em {existing}")
            return True, f"Vosk PT-BR pronto ({existing.name})"

        target_models_dir = get_writable_models_dir()
        target_model_dir = target_models_dir / "vosk-model-pt"
        target_models_dir.mkdir(parents=True, exist_ok=True)
        zip_path = target_models_dir / "vosk-model-small-pt-0.3.zip"

        report(25, "Baixando modelo PT-BR (~31 MB)...")
        _download_file(VOSK_SMALL_PT_URL, zip_path, report)

        if not zipfile.is_zipfile(zip_path):
            zip_path.unlink(missing_ok=True)
            return False, "Arquivo do modelo baixado está corrompido. Tente novamente."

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

    def reset(self) -> None:
        self.env_fast = 0.0
        self.env_slow = 0.0
        self.prev_env_fast = 0.0
        self.silence_seconds = 0.0
        self.continuous_syllables_without_pause = 0.0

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
        """Analisa um bloco PCM de 64ms e retorna métricas de voz e delta silábico."""
        self.elapsed_time += self.chunk_seconds
        rms, zcr = self.compute_rms_and_zcr(pcm_bytes)

        # Atualiza piso de ruído lentamente apenas em momentos calmos
        if rms < self.noise_floor * 1.9:
            self.noise_floor = (0.94 * self.noise_floor) + (0.06 * rms)
            self.noise_floor = max(0.002, min(self.noise_floor, 0.06))

        threshold = max(
            0.011 / max(0.4, self.sensitivity),
            self.noise_floor * (2.3 / max(0.5, self.sensitivity)),
        )
        zcr_ok = 0.008 <= zcr <= 0.46
        is_speech = rms > threshold and zcr_ok

        self.prev_env_fast = self.env_fast
        self.env_fast = (0.55 * rms) + (0.45 * self.env_fast)
        self.env_slow = (0.15 * rms) + (0.85 * self.env_slow)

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
            _ensure_private_pylib_on_path()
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
                    if self._vosk_rec.AcceptWaveform(pcm_bytes):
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
