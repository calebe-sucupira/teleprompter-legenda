"""Suite de testes automatizados para o Teleprompter em Legenda Inteligente."""

from __future__ import annotations

import array
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

from audio_tracker import (
    CHUNK_FRAMES,
    DEFAULT_VOSK_MODEL_DIR,
    SAMPLE_RATE,
    SyllableVoiceDetector,
    _is_valid_vosk_dir,
    find_vosk_model_dir,
)
from core_engine import (
    SmartScriptTracker,
    count_syllables_pt,
    normalize_word,
    parse_markdown_script,
    word_similarity,
)
from teleprompter_hud import TeleprompterHUD

SAMPLE_MULTI_SLIDE_SCRIPT = """# Roteiro de Apresentação Exemplo
**Apresentador:** Calebe Sucupira — Engenharia de Computação

---

## Slide 1: Capa
> Olá a todos, meu nome é Calebe Sucupira, sou da Engenharia de Computação, e hoje vou apresentar o seminário sobre *'Os fatores ambientais que afetam a geração solar fotovoltaica'*.
>
> De forma geral, esse trabalho faz uma revisão ampla sobre como condições reais de operação impactam a eficiência e a vida útil dos painéis solares.

---

## Slide 2: Contexto Global
> Na conferência climática, os países assumiram a meta de **triplicar** a capacidade mundial de energias renováveis até 2030, expandindo a geração para regiões mais quentes e áridas.

---

## Slide 3: Condições de Teste (STC vs. PTC)
> Antes de entrar nos fatores ambientais em si, os autores explicam como a potência de um painel solar é definida pelos fabricantes.
> O padrão mais usado na indústria é o **STC (*Standard Test Conditions*)**, que considera irradiação de 1000 W/m² e temperatura de célula de **25 °C**.

---

## Slide 4: Estratégias de Resfriamento
> Para mitigar o aquecimento excessivo dos módulos, o artigo revisa técnicas de **resfriamento** passivo e ativo, incluindo sistemas híbridos PV/T com melhor aproveitamento térmico.
"""


class CoreEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.words, self.lines, self.slides = parse_markdown_script(
            SAMPLE_MULTI_SLIDE_SCRIPT
        )

    def test_parse_markdown_slides_and_clean_formatting(self) -> None:
        self.assertEqual(len(self.slides), 4)
        self.assertTrue(self.slides[0].title.startswith("Slide 1:"))
        self.assertTrue(self.slides[-1].title.startswith("Slide 4:"))
        self.assertGreater(len(self.words), 100)
        self.assertGreater(len(self.lines), 10)

        for w in self.words:
            self.assertNotIn("*", w.text, f"Asterisco residual em {w.text}")
            self.assertFalse(w.text.startswith(">"), f"Citação residual em {w.text}")
            self.assertTrue(len(w.norm) > 0)

        for ln in self.lines:
            self.assertLessEqual(len(ln.words), 10)
            joined = " ".join(w.text for w in ln.words)
            self.assertLessEqual(len(joined), 58)

        # Verifica preservação de negrito em termos destacados do roteiro
        bold_norms = {w.norm for w in self.words if w.bold}
        self.assertIn("triplicar", bold_norms)
        self.assertIn("stc", bold_norms)
        self.assertIn("resfriamento", bold_norms)
        print(
            f"[PARSE OK] {len(self.slides)} slides, {len(self.lines)} linhas, "
            f"{len(self.words)} palavras ({len(bold_norms)} termos em negrito únicos)."
        )

    def test_tracker_ignores_fillers_and_aligns_accurately(self) -> None:
        tracker = SmartScriptTracker(self.words, self.lines, self.slides)
        spoken = [
            "então",
            "né",
            "olá",
            "a",
            "todos",
            "tipo",
            "meu",
            "nome",
            "é",
            "calebe",
            "sucupira",
            "sabe",
            "sou",
            "da",
            "engenharia",
            "de",
            "computação",
        ]
        res = tracker.process_spoken_words(spoken)
        self.assertEqual(normalize_word(res["ignored_filler"]), "sabe")
        next_word = self.words[tracker.current_word_idx]
        prev_word = self.words[tracker.current_word_idx - 1]
        self.assertEqual(prev_word.norm, "computacao")
        self.assertEqual(next_word.norm, "e")
        print(
            f"[ALIGN OK] Cursor após frase com vícios: idx={tracker.current_word_idx} "
            f"(anterior='{prev_word.text}', próxima='{next_word.text}', último caco ignorado='{res['ignored_filler']}')."
        )

    def test_tracker_incremental_partials_and_no_false_short_jump(self) -> None:
        tracker = SmartScriptTracker(self.words, self.lines, self.slides)
        partials = [
            ["olá"],
            ["olá", "a"],
            ["olá", "a", "todos"],
            ["olá", "a", "todos", "então", "cara"],
            ["olá", "a", "todos", "então", "cara", "de"],
        ]
        for p in partials:
            tracker.process_spoken_words(p)

        # Não deve saltar 9 palavras para "de" em "Engenharia de Computação"
        self.assertEqual(tracker.current_word_idx, 3)
        self.assertEqual(self.words[tracker.current_word_idx].norm, "meu")

        # Mas se pular diretamente por trigrama ("engenharia de computação")
        tracker.process_spoken_words(["engenharia", "de", "computação"])
        self.assertEqual(self.words[tracker.current_word_idx - 1].norm, "computacao")

    def test_syllable_counts_and_energy_advance(self) -> None:
        self.assertEqual(count_syllables_pt("sol"), 1)
        self.assertGreaterEqual(count_syllables_pt("computação"), 4)
        self.assertAlmostEqual(
            count_syllables_pt("computação,") - count_syllables_pt("computação"), 0.55
        )
        self.assertAlmostEqual(
            count_syllables_pt("computação.") - count_syllables_pt("computação"), 1.0
        )

        words, lines, slides = parse_markdown_script(
            "## Slide 1: Teste\n> Sol forte. Vento fresco."
        )
        tracker = SmartScriptTracker(words, lines, slides)
        moved_1 = tracker.advance_by_syllable_energy(1.1, is_silence_pause=False)
        self.assertTrue(moved_1)
        self.assertEqual(tracker.current_word_idx, 1)

        # Em fim de frase sem pausa, exige 1.15x (3.0 * 1.15 = 3.45)
        moved_mid = tracker.advance_by_syllable_energy(3.0, is_silence_pause=False)
        self.assertFalse(moved_mid)
        self.assertEqual(tracker.current_word_idx, 1)

        # Com micro-pausa de respiração, libera imediatamente
        moved_pause = tracker.advance_by_syllable_energy(0.1, is_silence_pause=True)
        self.assertTrue(moved_pause)
        self.assertEqual(tracker.current_word_idx, 2)
        print("[SYLLABLE OK] Contagem silábica e trava de fim de frase validados.")

    def test_partial_prefix_and_revision_matching(self) -> None:
        self.assertGreaterEqual(word_similarity("fotovol", "fotovoltaica"), 0.85)
        self.assertGreaterEqual(word_similarity("engenha", "Engenharia"), 0.85)
        self.assertGreaterEqual(word_similarity("computa", "Computação,"), 0.85)

        tracker = SmartScriptTracker(self.words, self.lines, self.slides)
        tracker.process_spoken_words(["olá", "a", "todos", "meu", "nome", "é", "caleb"])
        self.assertEqual(self.words[tracker.current_word_idx - 1].norm, "calebe")

        tracker.process_spoken_words(["sucupira", "sou", "da", "eng"])
        tracker.process_spoken_words(["sucupira", "sou", "da", "engenha"])
        self.assertEqual(self.words[tracker.current_word_idx - 1].norm, "engenharia")

        tracker.process_spoken_words(
            ["sucupira", "sou", "da", "engenharia", "de", "computa"], is_final=True
        )
        self.assertEqual(self.words[tracker.current_word_idx - 1].norm, "computacao")

        tracker.process_spoken_words(["e", "hoje", "vou", "apresent"], is_final=False)
        self.assertEqual(self.words[tracker.current_word_idx - 1].norm, "apresentar")
        print("[PREFIX/REV OK] Match de prefixos parciais e revisões de STT validados.")

    def test_no_double_advance_on_partial_refinement_with_repeated_words(self) -> None:
        words, lines, slides = parse_markdown_script(
            "## Slide 1: Teste\n> O painel solar aquece e o painel solar perde potência"
        )
        tracker = SmartScriptTracker(words, lines, slides)

        tracker.process_spoken_words(["o", "paine"], is_final=False)
        self.assertEqual(tracker.current_word_idx, 2)
        self.assertEqual(words[tracker.current_word_idx].norm, "solar")

        tracker.process_spoken_words(["o", "painel"], is_final=False)
        self.assertEqual(tracker.current_word_idx, 2)
        self.assertEqual(words[tracker.current_word_idx].norm, "solar")

        tracker.process_spoken_words(["o", "painel", "solar"], is_final=True)
        self.assertEqual(tracker.current_word_idx, 3)
        self.assertEqual(words[tracker.current_word_idx].norm, "aquece")
        print("[NO DOUBLE ADVANCE OK] Refinação parcial não pula palavras repetidas.")

    def test_hardware_can_and_tech_terms_never_get_stuck(self) -> None:
        script = (
            "## Slide 1: Arquitetura\n"
            "> O hardware CAN funciona muito bem na prática. "
            "Depois enviamos os frames no barramento principal. "
            "Por fim validamos cada mensagem recebida no nó."
        )
        words, lines, slides = parse_markdown_script(
            script, max_chars_per_line=36, max_words_per_line=6
        )

        t1 = SmartScriptTracker(words, lines, slides)
        t1.process_spoken_words(["o", "ardo", "ca"], is_final=True)
        self.assertEqual(words[t1.current_word_idx].norm, "funciona")

        t1b = SmartScriptTracker(words, lines, slides)
        t1b.process_spoken_words(["o", "hard", "cam"], is_final=True)
        self.assertEqual(words[t1b.current_word_idx].norm, "funciona")

        t2 = SmartScriptTracker(words, lines, slides)
        t2.process_spoken_words(["o"], is_final=False)
        self.assertEqual(words[t2.current_word_idx].norm, "hardware")
        t2.process_spoken_words(["o", "funciona"], is_final=True)
        self.assertEqual(words[t2.current_word_idx].norm, "muito")

        t3 = SmartScriptTracker(words, lines, slides)
        t3.set_word_index(1)  # "hardware"
        for _ in range(5):
            t3.advance_on_unrecognized_speech(0.064)
        self.assertEqual(words[t3.current_word_idx].norm, "hardware")
        t3.advance_on_unrecognized_speech(0.064)  # 6 * 0.064 = 0.384s >= 0.38s
        self.assertEqual(words[t3.current_word_idx].norm, "can")

        for _ in range(6):
            t3.advance_on_unrecognized_speech(0.064)
        self.assertEqual(words[t3.current_word_idx].norm, "funciona")

        self.assertGreaterEqual(len(lines), 4)
        t3.set_word_index(lines[1].end_word_idx)
        state = t3.get_display_state()
        self.assertEqual(state["line_1"].index, 1)
        self.assertEqual(state["prev_line"].index, 0)
        self.assertEqual(state["line_2"].index, 2)
        self.assertEqual(state["line_3"].index, 3)
        print("[TECH/CONTEXT OK] Destrave de 'hardware CAN' e contexto de 4 linhas validados.")

    def test_universal_unrecognized_words_and_anti_runaway(self) -> None:
        w1, l1, s1 = parse_markdown_script(
            "## Slide 1: Universal\n> O xyloquântico zambelê é azul com microfissuras e fotovoltaica forte"
        )
        t = SmartScriptTracker(w1, l1, s1)
        t.process_spoken_words(["o", "banana", "abacaxi", "é"], is_final=False)
        self.assertEqual(w1[t.current_word_idx].norm, "azul")

        t.process_spoken_words(["o", "banana", "abacaxi", "é", "azul", "com"], is_final=True)
        self.assertEqual(w1[t.current_word_idx].norm, "microfissuras")
        t.process_spoken_words(["micro", "figuras"], is_final=False)
        self.assertEqual(w1[t.current_word_idx].norm, "e")

        t.process_spoken_words(["micro", "figuras", "e"], is_final=True)
        self.assertEqual(w1[t.current_word_idx].norm, "fotovoltaica")
        t.process_spoken_words(["foto", "voltaica"], is_final=True)
        self.assertEqual(w1[t.current_word_idx].norm, "forte")

        t_imp = SmartScriptTracker(w1, l1, s1)
        t_imp.process_spoken_words(["o"], is_final=True)
        idx_before = t_imp.current_word_idx
        t_imp.process_spoken_words(
            ["deixa", "eu", "explicar", "melhor", "isso"], is_final=True
        )
        self.assertEqual(t_imp.current_word_idx, idx_before)
        for _ in range(25):
            self.assertFalse(t_imp.advance_on_unrecognized_speech(0.064))
        self.assertEqual(t_imp.current_word_idx, idx_before)

        t_imp.process_spoken_words(["xyloquântico", "zambelê", "é"], is_final=True)
        self.assertEqual(w1[t_imp.current_word_idx].norm, "azul")
        print("[UNIVERSAL OK] Palavras inéditas, compostas divididas e anti-disparo em improviso validados.")

    def test_numbers_acronyms_and_catchup(self) -> None:
        w1, l1, s1 = parse_markdown_script(
            "## Slide 1\n> Acompanho desde o TCC 2 utilizando o ESP32 e o RP2040 na bancada."
        )
        t1 = SmartScriptTracker(w1, l1, s1)
        t1.process_spoken_words(
            [
                "acompanho",
                "desde",
                "o",
                "tê",
                "cê",
                "cê",
                "dois",
                "utilizando",
                "o",
                "é",
                "esse",
                "pê",
                "trinta",
                "e",
                "dois",
                "e",
                "o",
                "érre",
                "pê",
                "vinte",
                "quarenta",
            ],
            is_final=True,
        )
        self.assertEqual(w1[t1.current_word_idx].norm, "na")

        w2, l2, s2 = parse_markdown_script(
            "## Slide 2\n> Até atingir 256 entra em Bus-Off. Reduz de 100 Hz para 50 Hz e 25 Hz."
        )
        t2 = SmartScriptTracker(w2, l2, s2)
        t2.process_spoken_words(
            [
                "até",
                "atingir",
                "duzentos",
                "e",
                "cinquenta",
                "e",
                "seis",
                "entra",
                "em",
                "bas",
                "of",
                "reduz",
                "de",
                "cem",
                "hertz",
                "para",
                "cinquenta",
                "hertz",
                "e",
                "vinte",
                "e",
                "cinco",
                "hertz",
            ],
            is_final=True,
        )
        self.assertEqual(t2.current_word_idx, len(w2))

        w3, l3, s3 = parse_markdown_script(
            "## Slide 1\n> Cumprimentar o professor Elvis Stancanelli e o professor Wagner Al-Alam, agradecendo por acompanharem."
        )
        t3 = SmartScriptTracker(w3, l3, s3)
        t3.process_spoken_words(
            [
                "cumprimentar",
                "o",
                "professor",
                "él",
                "estanca",
                "neli",
                "e",
                "o",
                "professor",
                "vagner",
                "ala",
                "agradecendo",
                "por",
                "acompanharem",
            ],
            is_final=True,
        )
        self.assertEqual(t3.current_word_idx, len(w3))
        print("[NUM/ACRONYM OK] Números por extenso, siglas e catch-up validados.")

    def test_voice_detector_and_similarity(self) -> None:
        self.assertGreaterEqual(word_similarity("fotovoltaica", "fotovoltaica,"), 1.0)
        self.assertGreaterEqual(word_similarity("apresentando", "apresentar"), 0.90)

        detector = SyllableVoiceDetector()
        silence = bytes(CHUNK_FRAMES * 2)
        res_sil = detector.process_chunk(silence)
        self.assertFalse(res_sil["is_speech"])
        self.assertEqual(res_sil["syllable_delta"], 0.0)

        samples = array.array(
            "h",
            (
                int(6500 * math.sin(2.0 * math.pi * 220.0 * i / SAMPLE_RATE))
                for i in range(CHUNK_FRAMES)
            ),
        )
        res_voice = detector.process_chunk(samples.tobytes())
        self.assertTrue(res_voice["is_speech"])
        self.assertGreater(res_voice["syllable_delta"], 0.0)

    def test_fan_wind_noise_suppression_without_blocking_speech(self) -> None:
        detector = SyllableVoiceDetector()
        self.assertEqual(detector.noise_suppression_level, 1)

        # Ruído contínuo de vento/ventilador em baixa frequência (45 Hz + 85 Hz)
        fan_samples = array.array(
            "h",
            (
                int(
                    3200 * math.sin(2.0 * math.pi * 45.0 * i / SAMPLE_RATE)
                    + 1200 * math.sin(2.0 * math.pi * 85.0 * i / SAMPLE_RATE)
                )
                for i in range(CHUNK_FRAMES)
            ),
        )
        fan_pcm = fan_samples.tobytes()
        raw_fan_rms, _ = SyllableVoiceDetector.compute_rms_and_zcr(fan_pcm)

        res_fan = {}
        for _ in range(18):  # ~1.15s para estabilizar envelope e piso de ruído estacionário
            res_fan = detector.process_chunk(fan_pcm)

        self.assertLess(res_fan["rms"], raw_fan_rms)
        self.assertFalse(res_fan["is_speech"])
        self.assertIn("cleaned_pcm", res_fan)

        # Calibração manual fixa o piso próximo ao ambiente atual
        calibrated_floor = detector.calibrate_noise_now()
        self.assertGreater(calibrated_floor, 0.004)

        # Fala humana modulada (240 Hz) por cima do mesmo ventilador deve destravar e avançar sílabas
        mixed_samples = array.array(
            "h",
            (
                max(
                    -32768,
                    min(
                        32767,
                        fan_samples[i]
                        + int(5200 * math.sin(2.0 * math.pi * 240.0 * i / SAMPLE_RATE)),
                    ),
                )
                for i in range(CHUNK_FRAMES)
            ),
        )
        res_mixed = detector.process_chunk(mixed_samples.tobytes())
        self.assertTrue(res_mixed["is_speech"])
        self.assertGreater(res_mixed["syllable_delta"], 0.0)

        # Modo nível 2 (forte) também preserva fala e reduz mais subgraves
        detector.noise_suppression_level = 2
        detector.reset()
        res_strong_voice = detector.process_chunk(mixed_samples.tobytes())
        self.assertTrue(res_strong_voice["is_speech"])
        print(
            f"[NOISE OK] Vento 45Hz filtrado (raw={raw_fan_rms:.3f} -> clean={res_fan['rms']:.3f}), "
            f"fala mista detectada (syl_delta={res_mixed['syllable_delta']:.2f})."
        )

    def test_find_vosk_model_dir_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dummy_dir = Path(tmpdir) / "vosk-model-pt"
            dummy_dir.mkdir()
            self.assertFalse(_is_valid_vosk_dir(dummy_dir))
            (dummy_dir / "final.mdl").write_bytes(b"")
            self.assertTrue(_is_valid_vosk_dir(dummy_dir))

        found = find_vosk_model_dir()
        if DEFAULT_VOSK_MODEL_DIR.exists():
            self.assertEqual(found, DEFAULT_VOSK_MODEL_DIR)
        print(f"[VOSK DIR OK] Validação de modelo PT-BR concluída (detectado={found}).")


class HeadlessHUDTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_hud_initializes_renders_and_cleans_up(self) -> None:
        hud = TeleprompterHUD(start_audio=True, persist_session=False)
        try:
            hud.show()
            self._app.processEvents()
            self.assertGreaterEqual(hud.combo_slides.count(), 2)

            hud.load_script_text(SAMPLE_MULTI_SLIDE_SCRIPT, source_name="Exemplo")
            self._app.processEvents()

            self.assertEqual(hud.combo_slides.count(), 4)
            l1 = hud.lbl_line1.text()
            l2 = hud.lbl_line2.text()
            self.assertIn("Olá", l1)
            self.assertTrue(len(l2) > 0)
            self.assertNotIn("*", l1)

            hud.combo_slides.setCurrentIndex(2)
            self._app.processEvents()
            self.assertIn("Antes", hud.lbl_line1.text())
            hud.tracker.step_lines(2)
            hud.render_subtitles()
            self.assertIn("STC", hud.lbl_line1.text() + hud.lbl_line2.text())

            hud.toggle_improv_freeze()
            self.assertTrue(hud._improv_frozen)
            hud.toggle_improv_freeze()
            self.assertFalse(hud._improv_frozen)

            hud.btn_settings.setChecked(True)
            self._app.processEvents()
            hud.combo_noise.setCurrentIndex(1)  # Ambiente Ruidoso (Forte)
            self._app.processEvents()
            self.assertEqual(hud.audio_thread.detector.noise_suppression_level, 2)
            hud.audio_thread.detector.env_slow = 0.025
            hud.btn_calibrate_noise.click()
            self._app.processEvents()
            self.assertAlmostEqual(hud.audio_thread.detector.noise_floor, 0.025, places=3)
            hud.combo_noise.setCurrentIndex(0)  # Volta para Ventilador (Moderado)
            self._app.processEvents()
            hud.btn_settings.setChecked(False)
            self._app.processEvents()

            print(
                f"[HUD OK] Janela headless inicializada ({hud.width()}x{hud.height()}), "
                f"{hud.combo_slides.count()} slides carregados."
            )
        finally:
            hud.cleanup()
            hud.close()

    def test_hud_persists_last_script_across_close_and_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = Path(tmpdir) / "last_session.json"
            hud1 = TeleprompterHUD(
                start_audio=False,
                state_file=state_file,
                persist_session=True,
            )
            try:
                hud1.load_script_text(
                    "## Slide 1: Teste Persistido\n> Meu roteiro salvo automaticamente ao fechar.",
                    source_name="MeuRoteiro.md",
                )
            finally:
                hud1.cleanup()
                hud1.close()

            self.assertTrue(state_file.exists())
            self.assertTrue((Path(tmpdir) / "ultimo_roteiro.md").exists())

            hud2 = TeleprompterHUD(
                start_audio=False,
                state_file=state_file,
                persist_session=True,
            )
            try:
                self._app.processEvents()
                self.assertIn("Meu roteiro salvo", hud2._raw_script_text)
                self.assertEqual(hud2._source_name, "MeuRoteiro.md")
                self.assertIn("Meu", hud2.lbl_line1.text())
            finally:
                hud2.cleanup()
                hud2.close()
        print("[PERSIST OK] Último roteiro salvo e restaurado após fechar/reabrir.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
