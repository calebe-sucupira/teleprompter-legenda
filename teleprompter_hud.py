"""Interface overlay PyQt5 estilo legenda karaokê no topo da tela."""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

# Em sessões Linux com X11/XWayland disponível, 'xcb' permite mover janelas frameless livremente
if (
    sys.platform.startswith("linux")
    and os.environ.get("DISPLAY")
    and os.environ.get("QT_QPA_PLATFORM", "") in ("", "wayland")
):
    os.environ["QT_QPA_PLATFORM"] = "xcb"

from PyQt5.QtCore import Qt, QPoint, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath
from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from audio_tracker import (
    AudioCaptureThread,
    _try_import_vosk,
    get_writable_models_dir,
    install_vosk_ptbr,
    is_vosk_ready,
)
from core_engine import (
    SmartScriptTracker,
    is_foreign_or_tech_token,
    parse_markdown_script,
)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SCRIPT_PATH = BASE_DIR / "roteiro.md"


def get_user_state_dir() -> Path:
    """Retorna pasta persistente do usuário para salvar o último roteiro usado."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        return base / "TeleprompterLegenda"
    xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return xdg_cfg / "teleprompter-legenda"

FALLBACK_DEMO_SCRIPT = """## Slide 1: Bem-vindo ao Teleprompter em Legenda
> Olá a todos! Este é o modo de **legenda inteligente** posicionado logo abaixo da webcam. Clique no botão **Roteiro** no topo para colar ou abrir o seu arquivo em Markdown ou texto.

## Slide 2: Controles Rápidos
> Use **Espaço** para pausar ou retomar, **I** para congelar durante um improviso livre e a **roda do mouse** para voltar ou avançar palavras a qualquer momento.
"""


class VoskInstallerThread(QThread):
    """Thread em segundo plano para instalar vosk e baixar modelo PT-BR."""

    progress = pyqtSignal(int, str)
    finished_install = pyqtSignal(bool, str)

    def run(self) -> None:
        ok, msg = install_vosk_ptbr(lambda pct, txt: self.progress.emit(pct, txt))
        self.finished_install.emit(ok, msg)


class VoiceMeterWidget(QWidget):
    """Pequeno medidor visual de nível de voz e indicador de fala ativa."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(44, 14)
        self._level = 0.0
        self._active = False
        self._frozen = False

    def update_level(self, level: float, active: bool, frozen: bool = False) -> None:
        self._level = max(0.0, min(1.0, level))
        self._active = active
        self._frozen = frozen
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        bars = 6
        gap = 2
        bar_w = (self.width() - (bars - 1) * gap) / bars
        h = self.height()

        for i in range(bars):
            thresh = (i + 1) / float(bars)
            lit = self._level >= (thresh - 0.12)
            bar_h = max(4.0, h * (0.38 + 0.62 * (i + 1) / bars))
            y = (h - bar_h) / 2.0
            x = i * (bar_w + gap)

            if self._frozen:
                color = QColor("#f59f00") if lit else QColor(255, 255, 255, 40)
            elif lit and self._active:
                color = QColor("#51cf66") if i < 4 else QColor("#ffe066")
            elif lit:
                color = QColor("#74c0fc")
            else:
                color = QColor(255, 255, 255, 38)

            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(int(x), int(y), int(bar_w), int(bar_h), 2, 2)


class GhostUnlockPill(QWidget):
    """Pílula flutuante clicável exibida apenas quando o Modo Fantasma está ativo."""

    unlock_requested = pyqtSignal()

    def __init__(self) -> None:
        super().__init__(
            None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Window
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        btn = QPushButton("Destravar HUD")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(20, 24, 33, 215);
                color: #ffe066;
                border: 1px solid rgba(255, 224, 102, 160);
                border-radius: 12px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: rgba(38, 46, 62, 240);
            }
            """
        )
        btn.clicked.connect(self.unlock_requested.emit)
        layout.addWidget(btn)
        self.adjustSize()


class ScriptEditorDialog(QDialog):
    """Diálogo simples para escolher roteiro ou editar/colar texto ao vivo."""

    def __init__(
        self,
        current_text: str,
        current_path: Optional[Path],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Editar ou Carregar Roteiro")
        self.resize(700, 500)
        self.selected_path: Optional[Path] = current_path
        self._result_text: Optional[str] = None

        self.setStyleSheet(
            """
            QDialog { background-color: #161a23; color: #f1f3f5; }
            QLabel { color: #ced4da; font-size: 12px; }
            QComboBox, QPlainTextEdit {
                background-color: #1f2532;
                color: #f8f9fa;
                border: 1px solid #343d52;
                border-radius: 6px;
                padding: 6px;
            }
            QPushButton {
                background-color: #2b3447;
                color: #f8f9fa;
                border: 1px solid #3f4b66;
                border-radius: 6px;
                padding: 6px 12px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #38445c; }
            QPushButton#primaryBtn {
                background-color: #228be6;
                border-color: #339af0;
            }
            """
        )

        root = QVBoxLayout(self)
        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Roteiros encontrados:"))

        self.combo_recent = QComboBox()
        self.combo_recent.addItem("Selecionar arquivo descoberto...", None)
        for p in self._discover_scripts():
            label = f"{p.parent.name}/{p.name}"
            self.combo_recent.addItem(label, p)
        self.combo_recent.currentIndexChanged.connect(self._on_pick_discovered)
        top_row.addWidget(self.combo_recent, 1)

        btn_open = QPushButton("Abrir arquivo...")
        btn_open.clicked.connect(self._on_browse_file)
        top_row.addWidget(btn_open)
        root.addLayout(top_row)

        hint = QLabel(
            "Dica: use '## Slide X: Título' para seções, '> ' para falas e '**palavra**' para destacar ênfase."
        )
        root.addWidget(hint)

        self.editor = QPlainTextEdit()
        self.editor.setPlainText(current_text)
        self.editor.setFont(QFont("Monospace", 10))
        root.addWidget(self.editor, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton("Cancelar")
        btn_cancel.clicked.connect(self.reject)
        btn_apply = QPushButton("Aplicar Roteiro")
        btn_apply.setObjectName("primaryBtn")
        btn_apply.clicked.connect(self._on_apply)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_apply)
        root.addLayout(btn_row)

    @staticmethod
    def _discover_scripts() -> list[Path]:
        found: list[Path] = []
        excluded = {"readme.md", "requirements.txt"}
        search_dirs = [BASE_DIR, BASE_DIR / "roteiros", get_user_state_dir()]
        if getattr(sys, "frozen", False) or not os.access(BASE_DIR, os.W_OK):
            search_dirs.extend(
                [
                    Path.home() / "Documentos",
                    Path.home() / "Documents",
                    Path.home() / "Documentos" / "roteiros",
                    Path.home() / "Documents" / "roteiros",
                ]
            )
        for d in search_dirs:
            if not d.exists():
                continue
            for ext in ("*.md", "*.txt"):
                for p in sorted(d.glob(ext)):
                    if p.name.lower() not in excluded and p not in found:
                        found.append(p)
        return found

    def _on_pick_discovered(self, idx: int) -> None:
        path = self.combo_recent.itemData(idx)
        if isinstance(path, Path) and path.exists():
            self.selected_path = path
            self.editor.setPlainText(path.read_text(encoding="utf-8"))

    def _on_browse_file(self) -> None:
        if self.selected_path is not None and self.selected_path.parent.exists():
            start_path = self.selected_path.parent
        elif not getattr(sys, "frozen", False) and os.access(BASE_DIR, os.W_OK):
            start_path = BASE_DIR
        elif (Path.home() / "Documentos").exists():
            start_path = Path.home() / "Documentos"
        elif (Path.home() / "Documents").exists():
            start_path = Path.home() / "Documents"
        else:
            start_path = Path.home()
        start_dir = str(start_path)
        fname, _ = QFileDialog.getOpenFileName(
            self,
            "Abrir Roteiro",
            start_dir,
            "Roteiros (*.md *.txt);;Todos os arquivos (*)",
        )
        if fname:
            path = Path(fname)
            self.selected_path = path
            self.editor.setPlainText(path.read_text(encoding="utf-8"))

    def _on_apply(self) -> None:
        self._result_text = self.editor.toPlainText()
        self.accept()

    def result_text(self) -> Optional[str]:
        return self._result_text


class TeleprompterHUD(QWidget):
    """HUD de legenda estilo karaokê fixado no topo central para leitura natural."""

    def __init__(
        self,
        script_path: Optional[Path] = None,
        start_audio: bool = True,
        state_file: Optional[Path] = None,
        persist_session: bool = True,
    ) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Window,
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.StrongFocus)

        self._hud_width = 820
        self._four_line_mode = True
        self._base_height = 208
        self._panel_opacity = 0.82
        self._font_size_l1 = 21
        self._speed_multiplier = 1.0
        self._listening = False
        self._improv_frozen = False
        self._ghost_mode = False
        self._mode = "syllable"  # "syllable" | "hybrid" | "manual"
        self._drag_offset: Optional[QPoint] = None
        self._user_moved: bool = False
        self._shown_once: bool = False
        self._last_stt_advance_ts = 0.0
        self._filler_brake_until = 0.0
        self._installer_thread: Optional[VoskInstallerThread] = None

        self._persist_session = persist_session
        self._state_file = (
            state_file if state_file is not None else (get_user_state_dir() / "last_session.json")
        )
        self._source_name: str = "Exemplo"
        self._script_path: Optional[Path] = None
        self._raw_script_text: str = ""
        self.tracker = SmartScriptTracker([], [], [])
        self._ghost_pill = GhostUnlockPill()
        self._ghost_pill.unlock_requested.connect(self.toggle_ghost_mode)

        self._build_ui()
        self._position_top_center()
        self._load_initial_script(script_path)

        self.audio_thread = AudioCaptureThread(self)
        self.audio_thread.voice_telemetry.connect(self._on_voice_telemetry)
        self.audio_thread.spoken_tokens_ready.connect(self._on_spoken_tokens)
        self.audio_thread.status_changed.connect(self._on_audio_status)

        vosk_ok, vosk_msg = is_vosk_ready()
        if vosk_ok:
            self._mode = "hybrid"
            hybrid_idx = self.combo_mode.findData("hybrid")
            if hybrid_idx >= 0:
                self.combo_mode.blockSignals(True)
                self.combo_mode.setCurrentIndex(hybrid_idx)
                self.combo_mode.blockSignals(False)
        self.audio_thread.set_mode(self._mode)

        self._refresh_vosk_controls()
        if start_audio:
            self._listening = True
            self.audio_thread.set_paused(False)
            self._update_play_button_style()
            self.audio_thread.start()
            if vosk_ok:
                self.lbl_status.setText(f"{vosk_msg} • Escuta ativa (pode falar)")
                self.lbl_status.setStyleSheet("color: #8ce99a; font-size: 11px;")
            else:
                self.lbl_status.setText("Escuta ativa (Ritmo da Voz) — pode falar")

        # Timer suave para atualizar pequenos estados visuais se necessário
        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(400)
        self._ui_timer.timeout.connect(self._sync_slide_combo_silently)
        self._ui_timer.start()

    def _build_ui(self) -> None:
        self.resize(self._hud_width, self._base_height)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 10)
        outer.setSpacing(5)

        # Marcador central discreto alinhado exatamente sob a lente da webcam
        cam_row = QHBoxLayout()
        cam_row.setContentsMargins(0, 0, 0, 0)
        cam_row.addStretch(1)
        self.webcam_marker = QLabel("▲ WEBCAM ▲")
        self.webcam_marker.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.webcam_marker.setStyleSheet(
            "color: rgba(116, 192, 252, 175); font-size: 9px; font-weight: 700; letter-spacing: 1px;"
        )
        cam_row.addWidget(self.webcam_marker)
        cam_row.addStretch(1)
        outer.addLayout(cam_row)

        # Barra superior ultra-compacta de controle
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)

        self.btn_play = QPushButton("▶ Escutar")
        self.btn_play.setToolTip("Iniciar/Pausar acompanhamento por voz (Espaço)")
        self.btn_play.setCursor(Qt.PointingHandCursor)
        self.btn_play.clicked.connect(self.toggle_listening)
        ctrl_row.addWidget(self.btn_play)

        self.vu_meter = VoiceMeterWidget()
        self.vu_meter.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        ctrl_row.addWidget(self.vu_meter)

        self.combo_mode = QComboBox()
        self.combo_mode.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_mode.setMinimumContentsLength(10)
        self.combo_mode.addItem("Ritmo da Voz", "syllable")
        self.combo_mode.addItem("Híbrido IA (PT-BR)", "hybrid")
        self.combo_mode.addItem("Manual", "manual")
        self.combo_mode.setToolTip("Modo de acompanhamento da fala")
        self.combo_mode.currentIndexChanged.connect(self._on_mode_changed)
        ctrl_row.addWidget(self.combo_mode)

        self.combo_slides = QComboBox()
        self.combo_slides.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_slides.setMinimumContentsLength(12)
        self.combo_slides.setMinimumWidth(110)
        self.combo_slides.setMaximumWidth(190)
        self.combo_slides.setToolTip("Pular diretamente para um slide")
        self.combo_slides.currentIndexChanged.connect(self._on_slide_selected)
        ctrl_row.addWidget(self.combo_slides, 1)

        self.btn_improv = QPushButton("Improviso")
        self.btn_improv.setCheckable(True)
        self.btn_improv.setToolTip("Congelar legenda para falar fora do roteiro (Tecla I)")
        self.btn_improv.clicked.connect(self.toggle_improv_freeze)
        ctrl_row.addWidget(self.btn_improv)

        self.btn_speed_down = QPushButton("-")
        self.btn_speed_down.setFixedWidth(24)
        self.btn_speed_down.setToolTip("Diminuir ritmo")
        self.btn_speed_down.clicked.connect(lambda: self._adjust_speed(-0.1))
        ctrl_row.addWidget(self.btn_speed_down)

        self.lbl_speed = QLabel("1.0x")
        self.lbl_speed.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.lbl_speed.setStyleSheet("color: #adb5bd; font-size: 11px; font-weight: 600;")
        ctrl_row.addWidget(self.lbl_speed)

        self.btn_speed_up = QPushButton("+")
        self.btn_speed_up.setFixedWidth(24)
        self.btn_speed_up.setToolTip("Aumentar ritmo")
        self.btn_speed_up.clicked.connect(lambda: self._adjust_speed(0.1))
        ctrl_row.addWidget(self.btn_speed_up)

        self.btn_font_down = QPushButton("A-")
        self.btn_font_down.setFixedWidth(28)
        self.btn_font_down.setToolTip("Diminuir fonte")
        self.btn_font_down.clicked.connect(lambda: self._adjust_font(-2))
        ctrl_row.addWidget(self.btn_font_down)

        self.btn_font_up = QPushButton("A+")
        self.btn_font_up.setFixedWidth(28)
        self.btn_font_up.setToolTip("Aumentar fonte")
        self.btn_font_up.clicked.connect(lambda: self._adjust_font(2))
        ctrl_row.addWidget(self.btn_font_up)

        self.btn_lines = QPushButton("4 Linhas")
        self.btn_lines.setToolTip("Alternar entre 4 linhas (contexto completo) e 2 linhas (compacto)")
        self.btn_lines.clicked.connect(self._toggle_line_mode)
        ctrl_row.addWidget(self.btn_lines)

        self.btn_settings = QPushButton("Ajustes")
        self.btn_settings.setCheckable(True)
        self.btn_settings.setToolTip("Opacidade, tolerância a cacos e voz offline")
        self.btn_settings.toggled.connect(self._toggle_settings_drawer)
        ctrl_row.addWidget(self.btn_settings)

        self.btn_ghost = QPushButton("Fantasma")
        self.btn_ghost.setToolTip("Tornar legenda atravessável pelo mouse (Tecla G)")
        self.btn_ghost.clicked.connect(self.toggle_ghost_mode)
        ctrl_row.addWidget(self.btn_ghost)

        self.btn_script = QPushButton("Roteiro")
        self.btn_script.setToolTip("Carregar ou editar roteiro")
        self.btn_script.clicked.connect(self.open_script_editor)
        ctrl_row.addWidget(self.btn_script)

        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedWidth(24)
        self.btn_close.setToolTip("Fechar teleprompter")
        self.btn_close.clicked.connect(self.close)
        ctrl_row.addWidget(self.btn_close)

        outer.addLayout(ctrl_row)

        # Painel expansível de ajustes finos (oculto por padrão para manter o HUD compacto)
        self.settings_drawer = QFrame()
        self.settings_drawer.setVisible(False)
        drawer_layout = QHBoxLayout(self.settings_drawer)
        drawer_layout.setContentsMargins(6, 4, 6, 4)
        drawer_layout.setSpacing(10)

        drawer_layout.addWidget(self._make_small_label("Opacidade:"))
        self.slider_opacity = QSlider(Qt.Horizontal)
        self.slider_opacity.setRange(35, 95)
        self.slider_opacity.setValue(82)
        self.slider_opacity.setFixedWidth(80)
        self.slider_opacity.valueChanged.connect(self._on_opacity_changed)
        drawer_layout.addWidget(self.slider_opacity)

        drawer_layout.addWidget(self._make_small_label("Tolerância a cacos:"))
        self.slider_improv = QSlider(Qt.Horizontal)
        self.slider_improv.setRange(0, 100)
        self.slider_improv.setValue(50)
        self.slider_improv.setFixedWidth(80)
        self.slider_improv.valueChanged.connect(self._on_improv_tolerance_changed)
        drawer_layout.addWidget(self.slider_improv)

        drawer_layout.addWidget(self._make_small_label("Sensib. Mic:"))
        self.slider_sens = QSlider(Qt.Horizontal)
        self.slider_sens.setRange(5, 18)
        self.slider_sens.setValue(10)
        self.slider_sens.setFixedWidth(70)
        self.slider_sens.valueChanged.connect(self._on_sensitivity_changed)
        drawer_layout.addWidget(self.slider_sens)

        self.btn_install_vosk = QPushButton("Baixar Voz PT-BR (~31 MB)")
        self.btn_install_vosk.clicked.connect(self._start_vosk_install)
        drawer_layout.addWidget(self.btn_install_vosk)

        self.install_progress = QProgressBar()
        self.install_progress.setFixedWidth(95)
        self.install_progress.setVisible(False)
        drawer_layout.addWidget(self.install_progress)

        drawer_layout.addStretch(1)
        outer.addWidget(self.settings_drawer)

        # Área principal de legendas Karaokê (contexto confortável de até 4 linhas)
        self.lbl_prev_line = QLabel()
        self.lbl_prev_line.setTextFormat(Qt.RichText)
        self.lbl_prev_line.setAlignment(Qt.AlignCenter)
        self.lbl_prev_line.setWordWrap(False)
        self.lbl_prev_line.setMinimumHeight(22)
        self.lbl_prev_line.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        outer.addWidget(self.lbl_prev_line)

        self.lbl_line1 = QLabel()
        self.lbl_line1.setTextFormat(Qt.RichText)
        self.lbl_line1.setAlignment(Qt.AlignCenter)
        self.lbl_line1.setWordWrap(False)
        self.lbl_line1.setMinimumHeight(38)
        self.lbl_line1.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        outer.addWidget(self.lbl_line1)

        self.lbl_line2 = QLabel()
        self.lbl_line2.setTextFormat(Qt.RichText)
        self.lbl_line2.setAlignment(Qt.AlignCenter)
        self.lbl_line2.setWordWrap(False)
        self.lbl_line2.setMinimumHeight(28)
        self.lbl_line2.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        outer.addWidget(self.lbl_line2)

        self.lbl_line3 = QLabel()
        self.lbl_line3.setTextFormat(Qt.RichText)
        self.lbl_line3.setAlignment(Qt.AlignCenter)
        self.lbl_line3.setWordWrap(False)
        self.lbl_line3.setMinimumHeight(24)
        self.lbl_line3.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        outer.addWidget(self.lbl_line3)

        # Rodapé mínimo de status / caco filtrado / progresso
        foot_row = QHBoxLayout()
        foot_row.setContentsMargins(4, 0, 4, 0)
        self.lbl_status = QLabel("Pronto • Aperte Espaço para iniciar a escuta")
        self.lbl_status.setStyleSheet("color: #9aa5b1; font-size: 11px;")
        self.lbl_status.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        foot_row.addWidget(self.lbl_status, 1)

        self.lbl_progress = QLabel("0.0%")
        self.lbl_progress.setStyleSheet("color: #74c0fc; font-size: 11px; font-weight: 600;")
        self.lbl_progress.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        foot_row.addWidget(self.lbl_progress)
        outer.addLayout(foot_row)

        self._apply_button_styles()

    @staticmethod
    def _make_small_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("color: #ced4da; font-size: 11px;")
        return lbl

    def _apply_button_styles(self) -> None:
        self.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(255, 255, 255, 22);
                color: #f1f3f5;
                border: 1px solid rgba(255, 255, 255, 36);
                border-radius: 6px;
                padding: 3px 7px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 42);
            }
            QPushButton:checked {
                background-color: rgba(245, 159, 0, 175);
                color: #11141a;
                border-color: #ffe066;
            }
            QComboBox {
                background-color: rgba(255, 255, 255, 22);
                color: #f1f3f5;
                border: 1px solid rgba(255, 255, 255, 36);
                border-radius: 6px;
                padding: 2px 6px;
                font-size: 11px;
            }
            QComboBox QAbstractItemView {
                background-color: #1c212c;
                color: #f8f9fa;
                selection-background-color: #228be6;
            }
            """
        )
        self._update_play_button_style()

    def _update_play_button_style(self) -> None:
        if self._listening and not self._improv_frozen:
            self.btn_play.setText("⏸ Ouvindo")
            self.btn_play.setStyleSheet(
                "QPushButton { background-color: rgba(64, 192, 87, 190); color: #0b1410; "
                "border: 1px solid #8ce99a; border-radius: 6px; padding: 3px 8px; "
                "font-size: 11px; font-weight: 700; }"
            )
        else:
            self.btn_play.setText("▶ Escutar")
            self.btn_play.setStyleSheet("")

    def _position_top_center(self) -> None:
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        w = min(self._hud_width, max(540, geo.width() - 20))
        self.resize(w, self.height())
        x = geo.x() + max(0, (geo.width() - w) // 2)
        y = geo.y() + 6
        self.move(x, y)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._shown_once:
            self._shown_once = True
            self._position_top_center()
            QTimer.singleShot(
                40,
                lambda: self._position_top_center() if (not self._user_moved and self.isVisible()) else None,
            )

    def _save_session_state(self) -> None:
        if not self._persist_session or not self._raw_script_text.strip():
            return
        if (
            self._raw_script_text.strip() == FALLBACK_DEMO_SCRIPT.strip()
            and not self._state_file.exists()
        ):
            return
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "text": self._raw_script_text,
                "source_name": self._source_name,
                "script_path": str(self._script_path) if self._script_path else None,
            }
            self._state_file.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            (self._state_file.parent / "ultimo_roteiro.md").write_text(
                self._raw_script_text,
                encoding="utf-8",
            )
        except Exception:
            pass

    def _load_initial_script(self, script_path: Optional[Path]) -> None:
        if script_path is not None and script_path.exists():
            self._script_path = script_path
            self.load_script_text(
                script_path.read_text(encoding="utf-8"),
                source_name=script_path.name,
                save_session=True,
            )
            return

        if self._persist_session and self._state_file.exists():
            try:
                data = json.loads(self._state_file.read_text(encoding="utf-8"))
                saved_text = data.get("text", "") if isinstance(data, dict) else ""
                if isinstance(saved_text, str) and saved_text.strip():
                    saved_path = data.get("script_path")
                    self._script_path = Path(saved_path) if saved_path else None
                    source_name = data.get("source_name") or (
                        self._script_path.name if self._script_path else "Último roteiro"
                    )
                    self.load_script_text(
                        saved_text,
                        source_name=source_name,
                        save_session=False,
                    )
                    return
            except Exception:
                pass

        if DEFAULT_SCRIPT_PATH.exists():
            self._script_path = DEFAULT_SCRIPT_PATH
            self.load_script_text(
                DEFAULT_SCRIPT_PATH.read_text(encoding="utf-8"),
                source_name=DEFAULT_SCRIPT_PATH.name,
                save_session=False,
            )
        else:
            self.load_script_text(FALLBACK_DEMO_SCRIPT, source_name="Exemplo", save_session=False)

    def _current_max_chars(self) -> int:
        return max(28, min(64, int(48 * 22 / self._font_size_l1)))

    def load_script_text(
        self, content: str, source_name: str = "Roteiro", save_session: bool = True
    ) -> None:
        self._raw_script_text = content
        self._source_name = source_name
        words, lines, slides = parse_markdown_script(
            content, max_chars_per_line=self._current_max_chars(), max_words_per_line=9
        )
        self.tracker.load_script(words, lines, slides)

        self.combo_slides.blockSignals(True)
        self.combo_slides.clear()
        for slide in slides:
            self.combo_slides.addItem(slide.title, slide.index)
        self.combo_slides.blockSignals(False)

        self.lbl_status.setText(
            f"{source_name} carregado ({len(slides)} slides, {len(words)} palavras)"
        )
        self.render_subtitles()
        if save_session:
            self._save_session_state()

    def _sync_slide_combo_silently(self) -> None:
        state = self.tracker.get_display_state()
        slide_idx = state["slide_index"]
        if 0 <= slide_idx < self.combo_slides.count() and self.combo_slides.currentIndex() != slide_idx:
            self.combo_slides.blockSignals(True)
            self.combo_slides.setCurrentIndex(slide_idx)
            self.combo_slides.blockSignals(False)

    @staticmethod
    def _format_plain_line(line, font_pt: int, color_css: str, bold_color_css: str) -> str:
        parts: list[str] = []
        for w in line.words:
            safe_txt = html.escape(w.text)
            c = bold_color_css if w.bold else color_css
            weight = "700" if w.bold else "500"
            style = f"color:{c}; font-weight:{weight};"
            if w.italic:
                style += " font-style:italic;"
            parts.append(f"<span style='{style}'>{safe_txt}</span>")
        return (
            f"<div style='font-family: \"Inter\", \"Ubuntu\", \"DejaVu Sans\", sans-serif; "
            f"font-size:{font_pt}pt;'>" + " ".join(parts) + "</div>"
        )

    def render_subtitles(self) -> None:
        state = self.tracker.get_display_state()
        prev_line = state["prev_line"]
        line1 = state["line_1"]
        line2 = state["line_2"]
        line3 = state["line_3"]
        active_pos = state["active_pos_in_line_1"]

        self.lbl_prev_line.setVisible(self._four_line_mode)
        self.lbl_line3.setVisible(self._four_line_mode)

        if line1 is None:
            self.lbl_prev_line.setText("")
            self.lbl_line1.setText(
                f"<span style='font-size:{self._font_size_l1}pt; color:#f8f9fa;'>Sem texto carregado.</span>"
            )
            self.lbl_line2.setText("")
            self.lbl_line3.setText("")
            self.lbl_progress.setText("0.0%")
            return

        if self._four_line_mode:
            if prev_line is not None:
                prev_pt = max(11, self._font_size_l1 - 7)
                self.lbl_prev_line.setText(
                    self._format_plain_line(
                        prev_line,
                        prev_pt,
                        "rgba(140, 155, 170, 130)",
                        "rgba(205, 185, 120, 145)",
                    )
                )
            else:
                self.lbl_prev_line.setText("")

        parts_1: list[str] = []
        for pos, w in enumerate(line1.words):
            safe_txt = html.escape(w.text)
            if pos < active_pos:
                # Palavras já passadas mantêm boa legibilidade para nunca se perder
                color = "#9fb1bc"
                weight = "600" if w.bold else "500"
                extra = ""
            elif pos == active_pos:
                # Destaque confortável na palavra atual
                color = "#ffe066"
                weight = "800"
                extra = "background-color: rgba(255, 224, 102, 45); border-radius: 3px;"
            elif pos == active_pos + 1:
                color = "#8ce99a" if not w.bold else "#ffd166"
                weight = "700"
                extra = ""
            else:
                color = "#ffd166" if w.bold else "#f8f9fa"
                weight = "800" if w.bold else "600"
                extra = ""

            style = f"color:{color}; font-weight:{weight}; {extra}"
            if w.italic:
                style += " font-style:italic;"
            parts_1.append(f"<span style='{style}'>{safe_txt}</span>")

        html_1 = (
            f"<div style='font-family: \"Inter\", \"Ubuntu\", \"DejaVu Sans\", sans-serif; "
            f"font-size:{self._font_size_l1}pt; letter-spacing:0.2px;'>"
            + " ".join(parts_1)
            + "</div>"
        )
        self.lbl_line1.setText(html_1)

        l2_size = max(12, self._font_size_l1 - 4)
        if line2 is not None:
            self.lbl_line2.setText(
                self._format_plain_line(
                    line2,
                    l2_size,
                    "rgba(222, 226, 230, 210)",
                    "rgba(255, 209, 102, 225)",
                )
            )
        elif state["completed"]:
            self.lbl_line2.setText(
                f"<div style='font-size:{l2_size}pt; color:rgba(140, 233, 154, 210);'>Fim do roteiro</div>"
            )
        else:
            self.lbl_line2.setText("")

        if self._four_line_mode:
            if line3 is not None:
                l3_size = max(11, self._font_size_l1 - 6)
                self.lbl_line3.setText(
                    self._format_plain_line(
                        line3,
                        l3_size,
                        "rgba(206, 212, 218, 140)",
                        "rgba(255, 209, 102, 165)",
                    )
                )
            else:
                self.lbl_line3.setText("")

        self.lbl_progress.setText(f"{state['progress_pct']:.1f}%")
        self._sync_slide_combo_silently()

    def _on_voice_telemetry(
        self, level: float, is_speech: bool, syl_delta: float, is_pause: bool
    ) -> None:
        self.vu_meter.update_level(level, is_speech, self._improv_frozen)
        if not self._listening or self._improv_frozen or self._mode == "manual":
            return

        moved = False
        if self._mode == "syllable":
            moved = self.tracker.advance_by_syllable_energy(
                syl_delta, is_pause, self._speed_multiplier
            )
        elif self._mode == "hybrid":
            # Destrava 1 palavra por vez quando há fala ativa em termos técnicos/não transcritos
            idx = self.tracker.current_word_idx
            if is_speech and idx < len(self.tracker.words):
                cur_w = self.tracker.words[idx]
                now = time.monotonic()
                in_filler_brake = (
                    now < self._filler_brake_until
                    and not is_foreign_or_tech_token(cur_w.text, cur_w.norm)
                )
                if not in_filler_brake:
                    moved = self.tracker.advance_on_unrecognized_speech(
                        0.064, self._speed_multiplier
                    )

        if moved:
            self.render_subtitles()

    def _on_spoken_tokens(self, tokens: list, is_final: bool) -> None:
        if not self._listening or self._improv_frozen or self._mode != "hybrid":
            return
        prev_filler = self.tracker.ignored_filler_last
        res = self.tracker.process_spoken_words(tokens, is_final=is_final)
        if res["position_changed"] or res["advanced_words"] > 0:
            self._last_stt_advance_ts = time.monotonic()
            self.render_subtitles()

        if res["ignored_filler"] and res["ignored_filler"] != prev_filler:
            self._filler_brake_until = time.monotonic() + 0.45
            self.lbl_status.setStyleSheet("color: #fcc419; font-size: 11px;")
            self.lbl_status.setText(
                f"Vício/caco ignorado: '{res['ignored_filler']}'"
            )
        elif res["heard_text"]:
            self.lbl_status.setStyleSheet("color: #9aa5b1; font-size: 11px;")
            self.lbl_status.setText(f"🎙 Ouvindo: \"{res['heard_text']}\"")

    def _on_audio_status(self, msg: str, is_unavailable: bool) -> None:
        self.lbl_status.setText(msg)
        if is_unavailable:
            self.lbl_status.setStyleSheet("color: #fcc419; font-size: 11px;")
        else:
            self.lbl_status.setStyleSheet("color: #9aa5b1; font-size: 11px;")

    def toggle_listening(self) -> None:
        if self._improv_frozen:
            self.toggle_improv_freeze()
            return
        self._listening = not self._listening
        self.audio_thread.set_paused(not self._listening)
        self._update_play_button_style()
        if self._listening:
            self.lbl_status.setText("Escuta ativa — fale no seu ritmo natural")
        else:
            self.lbl_status.setText("Escuta pausada")
            self.vu_meter.update_level(0.0, False, False)

    def toggle_improv_freeze(self) -> None:
        self._improv_frozen = not self._improv_frozen
        self.btn_improv.blockSignals(True)
        self.btn_improv.setChecked(self._improv_frozen)
        self.btn_improv.blockSignals(False)

        if self._improv_frozen:
            self.lbl_status.setText(
                "[IMPROVISO CONGELADO] Fale à vontade • aperte I ou Espaço p/ retomar"
            )
            self.lbl_status.setStyleSheet("color: #ffe066; font-size: 11px; font-weight: 700;")
        else:
            self.lbl_status.setStyleSheet("color: #9aa5b1; font-size: 11px;")
            self.lbl_status.setText("Retomado no ponto do roteiro")
        self._update_play_button_style()

    def _on_mode_changed(self, idx: int) -> None:
        mode = self.combo_mode.itemData(idx) or "syllable"
        if mode == "hybrid":
            ready, msg = is_vosk_ready()
            self._refresh_vosk_controls()
            if ready:
                self.lbl_status.setText(f"{msg} • Aperte Espaço para falar")
                self.lbl_status.setStyleSheet("color: #8ce99a; font-size: 11px;")
            else:
                self.lbl_status.setText(
                    f"{msg} Abrindo ajustes para download em 1 clique..."
                )
                self.btn_settings.setChecked(True)
                self.settings_drawer.setVisible(True)
                self._adjust_height_for_drawer()
        elif mode == "syllable":
            self.lbl_status.setStyleSheet("color: #9aa5b1; font-size: 11px;")
            self.lbl_status.setText("Modo Ritmo da Voz ativo")
        self._mode = mode
        self.audio_thread.set_mode(mode)
        if mode == "manual":
            self.lbl_status.setStyleSheet("color: #9aa5b1; font-size: 11px;")
            self.lbl_status.setText("Modo Manual (use setas do teclado ou roda do mouse)")

    def _on_slide_selected(self, idx: int) -> None:
        slide_idx = self.combo_slides.itemData(idx)
        if slide_idx is not None:
            self.tracker.jump_to_slide(int(slide_idx))
            self.render_subtitles()

    def _adjust_speed(self, delta: float) -> None:
        self._speed_multiplier = max(0.6, min(1.6, round(self._speed_multiplier + delta, 1)))
        self.lbl_speed.setText(f"{self._speed_multiplier:.1f}x")

    def _adjust_font(self, delta: int) -> None:
        self._font_size_l1 = max(15, min(32, self._font_size_l1 + delta))
        if self._raw_script_text:
            saved_idx = self.tracker.current_word_idx
            words, lines, slides = parse_markdown_script(
                self._raw_script_text,
                max_chars_per_line=self._current_max_chars(),
                max_words_per_line=9,
            )
            self.tracker.load_script(words, lines, slides)
            self.tracker.set_word_index(saved_idx)
        self.render_subtitles()
        self._adjust_height_for_drawer()
        self._position_top_center()

    def _toggle_line_mode(self) -> None:
        self._four_line_mode = not self._four_line_mode
        self._base_height = 208 if self._four_line_mode else 162
        self.btn_lines.setText("4 Linhas" if self._four_line_mode else "2 Linhas")
        self.render_subtitles()
        self._adjust_height_for_drawer()

    def _toggle_settings_drawer(self, checked: bool) -> None:
        self.settings_drawer.setVisible(checked)
        self._adjust_height_for_drawer()

    def _adjust_height_for_drawer(self) -> None:
        extra_font = max(0, (self._font_size_l1 - 21) * 4)
        extra_drawer = 38 if self.settings_drawer.isVisible() else 0
        self.resize(self.width(), self._base_height + extra_font + extra_drawer)

    def _on_opacity_changed(self, value: int) -> None:
        self._panel_opacity = value / 100.0
        self.update()

    def _on_improv_tolerance_changed(self, value: int) -> None:
        self.audio_thread.set_improv_tolerance(value / 100.0)

    def _on_sensitivity_changed(self, value: int) -> None:
        self.audio_thread.set_sensitivity(value / 10.0)

    def _refresh_vosk_controls(self) -> None:
        ready, msg = is_vosk_ready()
        if ready:
            self.btn_install_vosk.setText("Vosk PT-BR Pronto ✓")
            self.btn_install_vosk.setEnabled(False)
        else:
            self.btn_install_vosk.setText("Baixar Voz PT-BR (~31 MB)")
            self.btn_install_vosk.setEnabled(True)

    def _start_vosk_install(self) -> None:
        if self._installer_thread is not None and self._installer_thread.isRunning():
            return
        self.btn_install_vosk.setEnabled(False)
        self.install_progress.setValue(0)
        self.install_progress.setVisible(True)
        self._installer_thread = VoskInstallerThread(self)
        self._installer_thread.progress.connect(self._on_vosk_progress)
        self._installer_thread.finished_install.connect(self._on_vosk_finished)
        self._installer_thread.start()

    def _on_vosk_progress(self, pct: int, msg: str) -> None:
        self.install_progress.setValue(pct)
        self.lbl_status.setText(msg)

    def _on_vosk_finished(self, ok: bool, msg: str) -> None:
        self.install_progress.setVisible(False)
        self._refresh_vosk_controls()
        self.lbl_status.setText(msg)
        if ok:
            self.lbl_status.setStyleSheet("color: #8ce99a; font-size: 11px;")
            hybrid_idx = self.combo_mode.findData("hybrid")
            if hybrid_idx >= 0 and self.combo_mode.currentIndex() != hybrid_idx:
                self.combo_mode.setCurrentIndex(hybrid_idx)
            else:
                self._mode = "hybrid"
                self.audio_thread.set_mode("hybrid")
        else:
            self.lbl_status.setStyleSheet("color: #fcc419; font-size: 11px;")
            if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                QMessageBox.warning(self, "Falha ao baixar voz PT-BR", msg)

    def toggle_ghost_mode(self) -> None:
        self._ghost_mode = not self._ghost_mode
        pos = self.pos()
        self.setWindowFlag(Qt.WindowTransparentForInput, self._ghost_mode)
        self.show()
        self.move(pos)

        if self._ghost_mode:
            pill_x = self.x() + self.width() - self._ghost_pill.width() - 6
            pill_y = max(0, self.y() + 2)
            self._ghost_pill.move(pill_x, pill_y)
            self._ghost_pill.show()
            self.lbl_status.setText("Modo Fantasma ativo (clique em Destravar HUD no canto)")
        else:
            self._ghost_pill.hide()
            self.lbl_status.setText("HUD destravado")

    def open_script_editor(self) -> None:
        dlg = ScriptEditorDialog(self._raw_script_text, self._script_path, self)
        if dlg.exec_() == QDialog.Accepted:
            new_text = dlg.result_text()
            if new_text is not None:
                self._script_path = dlg.selected_path
                name = self._script_path.name if self._script_path else "Texto editado"
                self.load_script_text(new_text, source_name=name)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect.x(), rect.y(), rect.width(), rect.height(), 14, 14)

        alpha = int(255 * self._panel_opacity)
        painter.fillPath(path, QColor(14, 17, 24, alpha))

        border_color = (
            QColor(255, 224, 102, 165)
            if self._improv_frozen
            else QColor(116, 192, 252, 95)
        )
        painter.setPen(border_color)
        painter.drawPath(path)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._user_moved = True
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
            self.setCursor(Qt.ClosedHandCursor)
            platform = (QApplication.platformName() or "").lower()
            if "wayland" in platform and self.windowHandle() is not None:
                if self.windowHandle().startSystemMove():
                    self._drag_offset = None
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self._user_moved = True
            self.move(event.globalPos() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None
        self.setCursor(Qt.ArrowCursor)

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta == 0:
            return
        step = -1 if delta > 0 else 1
        if event.modifiers() & Qt.ShiftModifier:
            self.tracker.step_lines(step)
        else:
            self.tracker.step_words(step)
        self.render_subtitles()
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if event.modifiers() & Qt.ControlModifier:
            if key == Qt.Key_Left:
                self._user_moved = True
                self.move(self.x() - 25, self.y())
                return
            if key == Qt.Key_Right:
                self._user_moved = True
                self.move(self.x() + 25, self.y())
                return
            if key == Qt.Key_Up:
                self._user_moved = True
                self.move(self.x(), self.y() - 25)
                return
            if key == Qt.Key_Down:
                self._user_moved = True
                self.move(self.x(), self.y() + 25)
                return
            if key in (Qt.Key_R, Qt.Key_Home):
                self._user_moved = False
                self._position_top_center()
                return
        if key == Qt.Key_Space:
            self.toggle_listening()
        elif key == Qt.Key_I:
            self.toggle_improv_freeze()
        elif key == Qt.Key_Right:
            self.tracker.step_words(1)
            self.render_subtitles()
        elif key == Qt.Key_Left:
            self.tracker.step_words(-1)
            self.render_subtitles()
        elif key == Qt.Key_Down:
            self.tracker.step_lines(1)
            self.render_subtitles()
        elif key == Qt.Key_Up:
            self.tracker.step_lines(-1)
            self.render_subtitles()
        elif key == Qt.Key_PageDown:
            cur_slide = self.tracker.get_display_state()["slide_index"]
            self.tracker.jump_to_slide(cur_slide + 1)
            self.render_subtitles()
        elif key == Qt.Key_PageUp:
            cur_slide = self.tracker.get_display_state()["slide_index"]
            self.tracker.jump_to_slide(cur_slide - 1)
            self.render_subtitles()
        elif key == Qt.Key_G:
            self.toggle_ghost_mode()
        elif key == Qt.Key_Escape:
            if self._ghost_mode:
                self.toggle_ghost_mode()
            else:
                self.close()
        else:
            super().keyPressEvent(event)

    def cleanup(self) -> None:
        self._save_session_state()
        self._ui_timer.stop()
        self._ghost_pill.close()
        if hasattr(self, "audio_thread") and self.audio_thread.isRunning():
            self.audio_thread.stop_capture()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.cleanup()
        super().closeEvent(event)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Teleprompter em Legenda Inteligente (HUD)")
    parser.add_argument("script", nargs="?", help="Caminho opcional para roteiro .md ou .txt")
    parser.add_argument(
        "--install-vosk",
        action="store_true",
        help="Instala vosk e baixa modelo PT-BR (~31 MB) antes de abrir",
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="Verifica se o vosk carrega (sem abrir janela) e grava o resultado em JSON",
    )
    parser.add_argument(
        "--self-check-out",
        default="teleprompter_selfcheck.json",
        help="Arquivo de saída do --self-check",
    )
    args = parser.parse_args(argv)

    if args.self_check:
        ok, err = _try_import_vosk()
        result = {
            "vosk_import": ok,
            "error": err,
            "frozen": bool(getattr(sys, "frozen", False)),
            "models_dir": str(get_writable_models_dir()),
        }
        Path(args.self_check_out).write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result))
        return 0 if ok else 1

    if args.install_vosk:
        ok, msg = install_vosk_ptbr(lambda pct, txt: print(f"[{pct:3d}%] {txt}"))
        print(msg)
        if not ok:
            return 1
        if args.script is None:
            return 0

    app = QApplication(sys.argv)
    script_path = Path(args.script).expanduser() if args.script else None
    hud = TeleprompterHUD(script_path=script_path)
    hud.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
