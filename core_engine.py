"""Motor de processamento de roteiro, contagem silábica e alinhamento de fala."""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

FILLER_WORDS_PT: set[str] = {
    "ne",
    "neh",
    "tipo",
    "entao",
    "assim",
    "sabe",
    "digamos",
    "basicamente",
    "olha",
    "veja",
    "bom",
    "bem",
    "ali",
    "aqui",
    "cara",
    "gente",
    "pessoal",
    "certo",
    "ok",
    "ta",
    "eh",
    "ah",
    "hum",
    "uhum",
    "enfim",
    "inclusive",
    "praticamente",
    "realmente",
    "justamente",
    "na",
    "verdade",
}

SHORT_FUNCTION_WORDS_PT: set[str] = {
    "a",
    "o",
    "e",
    "de",
    "da",
    "do",
    "em",
    "no",
    "na",
    "um",
    "uma",
    "se",
    "os",
    "as",
    "ao",
    "aos",
    "por",
    "com",
    "que",
    "pra",
    "pro",
    "para",
    "como",
    "mais",
    "mas",
    "ou",
    "ja",
    "so",
    "nao",
}

TECH_PHONETIC_ALIASES_PT: dict[str, set[str]] = {
    "hardware": {"hardware", "arduer", "ardo", "ardua", "hard", "raduer", "raro", "radio", "ar"},
    "can": {"can", "ca", "cam", "cao", "kan", "quem", "com", "cana", "ken"},
    "canh": {"canh", "can", "ca", "cam", "aga"},
    "canl": {"canl", "can", "ca", "cam", "ele"},
    "software": {"software", "soft", "softer", "sofre", "sofit"},
    "frame": {"frame", "frames", "freime", "freimes", "freme", "freio"},
    "frames": {"frame", "frames", "freime", "freimes", "freme", "freio"},
    "bus": {"bus", "bas", "boas", "bois", "buz"},
    "busoff": {"busoff", "basofe", "bus", "bof", "bofe", "off", "ofe"},
    "bit": {"bit", "bits", "bite", "bites", "bi", "bitch"},
    "bits": {"bit", "bits", "bite", "bites", "bi", "bitch"},
    "byte": {"byte", "bytes", "baite", "baites"},
    "bytes": {"byte", "bytes", "baite", "baites"},
    "buffer": {"buffer", "bafer", "bofe", "bufer"},
    "chip": {"chip", "xipe", "chipe", "tipe"},
    "clock": {"clock", "cloque", "cloc", "coloque"},
    "delay": {"delay", "delei", "dilei", "lei"},
    "loop": {"loop", "lupe", "lupi", "lupa"},
    "node": {"node", "nodes", "no", "nos", "nodi"},
    "nodes": {"node", "nodes", "no", "nos", "nodi"},
    "gateway": {"gateway", "gueite", "geituei", "jeito"},
    "controller": {"controller", "controler", "controlador", "controle"},
    "transceiver": {"transceiver", "transeiver", "transceptor", "trans"},
    "payload": {"payload", "peiloud", "peilo", "pelo"},
    "overhead": {"overhead", "overred", "over"},
    "baud": {"baud", "baude", "balde", "bitrate", "bitreite"},
    "bitrate": {"baud", "baude", "balde", "bitrate", "bitreite"},
    "tcc": {"tcc", "tese", "te", "ce"},
    "esp32": {"esp32", "esp", "esse", "espe", "trinta"},
    "rp2040": {"rp2040", "rp", "erre", "erripe", "vinte", "quarenta"},
    "stm32": {"stm32", "stm", "esse", "trinta"},
    "2n2222": {"2n2222", "dois", "ene", "vinte"},
    "throttling": {"throttling", "trotlin", "trotling", "trotil", "trote", "trot"},
    "tec": {"tec", "teque", "tequi", "te", "tech"},
    "rec": {"rec", "reque", "reki", "re"},
    "twai": {"twai", "tuai", "toai", "uai"},
    "ecu": {"ecu", "ecus", "ese", "eku", "ce"},
    "ecus": {"ecu", "ecus", "ese", "ekus", "ces"},
    "autosar": {"autosar", "autozar", "auto", "altosar"},
    "freertos": {"freertos", "frirtos", "fri", "rtos"},
    "firmware": {"firmware", "firmo", "firm", "firme"},
    "fifo": {"fifo", "fifu", "fino"},
    "latestonly": {"latestonly", "leite", "leitest", "only", "onli"},
    "hz": {"hz", "hertz", "herts", "ertz", "her"},
    "mhz": {"mhz", "megahertz", "mega"},
    "ms": {"ms", "milissegundos", "milissegundo", "mili"},
    "us": {"us", "microssegundos", "microssegundo", "micro"},
    "v": {"v", "volts", "volt", "ve"},
    "kbits": {"kbits", "kilobits", "kbit", "quilo", "kilo"},
    "pio": {"pio", "piu"},
    "ack": {"ack", "aque", "aki", "ace"},
}

PT_NUMBER_WORDS_TO_DIGITS: dict[str, str] = {
    "zero": "0",
    "um": "1",
    "uma": "1",
    "primeiro": "1",
    "primeira": "1",
    "dois": "2",
    "duas": "2",
    "segundo": "2",
    "segunda": "2",
    "tres": "3",
    "terceiro": "3",
    "terceira": "3",
    "quatro": "4",
    "quarto": "4",
    "quarta": "4",
    "cinco": "5",
    "seis": "6",
    "meia": "6",
    "sete": "7",
    "oito": "8",
    "nove": "9",
    "dez": "10",
    "onze": "11",
    "doze": "12",
    "treze": "13",
    "quatorze": "14",
    "catorze": "14",
    "quinze": "15",
    "dezesseis": "16",
    "dezessete": "17",
    "dezoito": "18",
    "dezenove": "19",
    "vinte": "20",
    "trinta": "30",
    "quarenta": "40",
    "cinquenta": "50",
    "sessenta": "60",
    "setenta": "70",
    "oitenta": "80",
    "noventa": "90",
    "cem": "100",
    "cento": "100",
    "duzentos": "200",
    "duzentas": "200",
    "trezentos": "300",
    "quatrocentos": "400",
    "quinhentos": "500",
    "seiscentos": "600",
    "setecentos": "700",
    "oitocentos": "800",
    "novecentos": "900",
    "mil": "1000",
    "meio": "05",
    "mais": "1",
    "menos": "1",
}

_NON_PT_FINAL_CONSONANTS = {"b", "c", "d", "f", "g", "k", "n", "p", "t", "v", "x"}

_SUBSCRIPT_MAP = str.maketrans("₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹µμ", "01234567890123456789uu")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+")
_MD_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_STRONG_PUNCT = {".", "!", "?", ":"}
_MEDIUM_PUNCT = {",", ";", "—", "–"}


def normalize_word(word: str) -> str:
    """Remove acentos, converte para minúsculas e remove pontuação."""
    if not word:
        return ""
    cleaned = word.translate(_SUBSCRIPT_MAP)
    decomposed = unicodedata.normalize("NFKD", cleaned)
    without_accents = "".join(
        ch for ch in decomposed if not unicodedata.combining(ch)
    ).lower()
    return re.sub(r"[^a-z0-9]", "", without_accents)


def is_foreign_or_tech_token(raw_text: str, norm_text: str) -> bool:
    """Identifica siglas técnicas, números ou termos em inglês difíceis para STT PT-BR."""
    if not norm_text:
        return False
    if norm_text in TECH_PHONETIC_ALIASES_PT:
        return True
    if not norm_text.isalpha():
        return True

    upper_count = sum(1 for ch in raw_text if ch.isupper())
    if upper_count >= 2 or "_" in raw_text or "/" in raw_text:
        return True

    for pat in ("w", "k", "y", "th", "sh", "ee", "oo", "ff", "ll", "tt"):
        if pat in norm_text:
            return True

    if norm_text[-1] in _NON_PT_FINAL_CONSONANTS:
        return True

    return False


def phonetic_stem_pt(word: str) -> str:
    """Gera uma raiz fonética simplificada para português brasileiro e termos técnicos."""
    norm = normalize_word(word)
    if not norm:
        return ""

    # Simplificações fonéticas comuns do PT-BR + estrangeirismos
    stem = norm.replace("ç", "s")
    stem = stem.replace("ss", "s").replace("sc", "s").replace("xc", "s")
    stem = stem.replace("ch", "x")
    stem = stem.replace("qu", "k")
    stem = stem.replace("ph", "f")
    stem = stem.replace("th", "t").replace("sh", "x")
    stem = stem.replace("ee", "i").replace("oo", "u").replace("ea", "i")
    stem = stem.replace("w", "u").replace("y", "i")
    for dbl in ("ll", "tt", "pp", "dd", "ff", "gg", "mm", "nn", "rr"):
        stem = stem.replace(dbl, dbl[0])
    if stem.startswith("h") and len(stem) > 3:
        stem = stem[1:]

    if stem.endswith("z") and len(stem) > 2:
        stem = stem[:-1] + "s"
    if stem.endswith("m") and len(stem) > 2:
        stem = stem[:-1] + "n"

    if len(stem) >= 6:
        for suffix in (
            "amento",
            "imento",
            "ando",
            "endo",
            "indo",
            "aram",
            "eram",
            "iram",
            "am",
            "em",
            "ar",
            "er",
            "ir",
            "s",
        ):
            if stem.endswith(suffix) and (len(stem) - len(suffix)) >= 4:
                stem = stem[: -len(suffix)]
                break

    return stem


def word_similarity(spoken: str, target: str) -> float:
    """Calcula a similaridade entre uma palavra falada e a palavra do roteiro."""
    norm_spoken = normalize_word(spoken)
    norm_target = normalize_word(target)
    if not norm_spoken or not norm_target:
        return 0.0
    if norm_spoken == norm_target:
        return 1.0

    if (
        norm_target in TECH_PHONETIC_ALIASES_PT
        and norm_spoken in TECH_PHONETIC_ALIASES_PT[norm_target]
    ) or (
        norm_spoken in TECH_PHONETIC_ALIASES_PT
        and norm_target in TECH_PHONETIC_ALIASES_PT[norm_spoken]
    ):
        return 0.90

    if norm_target.isdigit() and norm_spoken in PT_NUMBER_WORDS_TO_DIGITS:
        digit_val = PT_NUMBER_WORDS_TO_DIGITS[norm_spoken]
        if digit_val == norm_target:
            return 0.95
        if (
            len(norm_target) >= 2
            and len(digit_val) == len(norm_target)
            and digit_val[0] == norm_target[0]
        ):
            return 0.90
        stripped_d = digit_val.rstrip("0") or "0"
        if stripped_d in norm_target:
            return 0.78

    if any(ch.isdigit() for ch in norm_target) and any(ch.isalpha() for ch in norm_target):
        alpha_part = re.sub(r"[^a-z]", "", norm_target)
        if len(alpha_part) >= 2 and (
            norm_spoken == alpha_part
            or (len(norm_spoken) >= 3 and alpha_part.startswith(norm_spoken))
        ):
            return 0.88

    stem_spoken = phonetic_stem_pt(norm_spoken)
    stem_target = phonetic_stem_pt(norm_target)
    if stem_spoken == stem_target and len(norm_spoken) >= 3 and len(norm_target) >= 3:
        return 0.92

    # Match de prefixo parcial criterioso para não disparar cedo demais
    if len(norm_spoken) >= 5 and len(norm_spoken) >= int(len(norm_target) * 0.65):
        if norm_target.startswith(norm_spoken) or stem_target.startswith(stem_spoken):
            return 0.88

    return difflib.SequenceMatcher(None, stem_spoken, stem_target).ratio()


_HOMORGANIC_TRANS = str.maketrans("bvdzqmnl", "pftsknnr")


def phonetic_skeleton_pt(word: str) -> str:
    """Agrupa consoantes homorgânicas preservando vogais para match tolerante."""
    stem = phonetic_stem_pt(word)
    if not stem:
        return ""
    stem = stem.replace("ce", "se").replace("ci", "si").replace("c", "k")
    stem = stem.replace("ge", "xe").replace("gi", "xi").replace("gu", "k").replace("g", "k")
    stem = stem.replace("j", "x")
    skel = stem.translate(_HOMORGANIC_TRANS)
    # Remove consoantes dobradas produzidas pelo mapeamento
    collapsed: list[str] = []
    for ch in skel:
        if not collapsed or ch != collapsed[-1]:
            collapsed.append(ch)
    return "".join(collapsed)


def compound_word_similarity(prev_spoken: str, spoken: str, target: str) -> float:
    """Calcula similaridade quando o STT divide uma palavra composta em duas."""
    norm_prev = normalize_word(prev_spoken)
    norm_spoken = normalize_word(spoken)
    norm_target = normalize_word(target)
    if len(norm_prev) < 2 or len(norm_spoken) < 2 or len(norm_target) < 6:
        return 0.0

    merged = norm_prev + norm_spoken
    if len(merged) < 5:
        return 0.0

    direct = word_similarity(merged, norm_target)
    skel_merged = phonetic_skeleton_pt(merged)
    skel_target = phonetic_skeleton_pt(norm_target)
    skel_sim = difflib.SequenceMatcher(None, skel_merged, skel_target).ratio()
    return max(direct, skel_sim)


def count_syllables_pt(word: str) -> float:
    """Estima sílabas faladas e adiciona peso de pausa para pontuação."""
    stripped = (word or "").strip()
    norm = normalize_word(stripped)
    if not norm:
        return 1.0

    letters_only = re.sub(r"[^a-z]", "", norm)
    if letters_only:
        vowel_groups = len(_VOWEL_GROUP_RE.findall(letters_only))
        base_syllables = max(1, vowel_groups)
    else:
        # Números e siglas numéricas: estimativa proporcional ao tamanho
        base_syllables = max(1, min(6, len(norm)))

    pause_weight = 0.0
    if "%" in stripped:
        base_syllables += 1

    trailing = stripped.rstrip("\"'”’)]}*")
    if trailing:
        last_ch = trailing[-1]
        if last_ch in _STRONG_PUNCT:
            pause_weight = 1.0
        elif last_ch in _MEDIUM_PUNCT:
            pause_weight = 0.55

    if pause_weight == 0.0:
        return base_syllables
    return float(base_syllables) + pause_weight


@dataclass
class ScriptWord:
    """Representa uma palavra do roteiro com metadados de leitura e entonação."""

    index: int
    text: str
    norm: str
    bold: bool = False
    italic: bool = False
    syllables: float = 1.0
    slide_index: int = 0
    line_index: int = 0
    end_of_sentence: bool = False


@dataclass
class SubtitleLine:
    """Representa uma linha curta de legenda exibida no topo da tela."""

    index: int
    slide_index: int
    slide_title: str
    words: list[ScriptWord] = field(default_factory=list)
    start_word_idx: int = 0
    end_word_idx: int = 0


@dataclass
class SlideSection:
    """Representa uma seção/slide extraída do roteiro."""

    index: int
    title: str
    start_word_idx: int
    start_line_idx: int


def _strip_heading_markdown(text: str) -> str:
    cleaned = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)
    cleaned = cleaned.replace("`", "")
    return cleaned.strip()


def _tokenize_inline_markdown(text: str) -> list[tuple[str, bool, bool]]:
    """Extrai palavras preservando flags de negrito e itálico sem asteriscos literais."""
    segments: list[tuple[str, bool, bool]] = []
    bold = False
    italic = False
    buf: list[str] = []
    i = 0
    n = len(text)

    while i < n:
        if text[i] == "*":
            run_end = i
            while run_end < n and text[run_end] == "*":
                run_end += 1
            count = run_end - i

            # Ignora asterisco literal solto no meio de expressões matemáticas simples
            if buf:
                segments.append(("".join(buf), bold, italic))
                buf.clear()

            if count >= 3:
                bold = not bold
                italic = not italic
            elif count == 2:
                bold = not bold
            else:
                italic = not italic
            i = run_end
            continue

        if text[i] == "`":
            i += 1
            continue

        buf.append(text[i])
        i += 1

    if buf:
        segments.append(("".join(buf), bold, italic))

    raw_tokens: list[tuple[str, bool, bool]] = []
    for seg_text, seg_bold, seg_italic in segments:
        # Quebra nos espaços preservando pontuação anexa à palavra
        for part in seg_text.split():
            cleaned_part = part.replace("*", "")
            if not cleaned_part:
                continue
            raw_tokens.append((cleaned_part, seg_bold, seg_italic))

    # Une tokens puramente de pontuação (ex.: "—", "—,") à palavra anterior
    # para que o rastreador não trave em símbolos não pronunciáveis.
    merged: list[tuple[str, bool, bool]] = []
    for tok_text, tok_bold, tok_italic in raw_tokens:
        if not normalize_word(tok_text):
            if merged:
                prev_text, prev_bold, prev_italic = merged[-1]
                merged[-1] = (f"{prev_text} {tok_text}", prev_bold, prev_italic)
            continue
        merged.append((tok_text, tok_bold, tok_italic))

    return merged


def _extract_paragraphs(content: str) -> list[tuple[str, str]]:
    """Extrai blocos de fala associados aos títulos de slides."""
    lines = content.splitlines()
    has_quotes = any(line.lstrip().startswith(">") for line in lines)

    current_title = "Roteiro"
    seen_slide_heading = False
    paragraphs: list[tuple[str, str]] = []
    buffer: list[str] = []

    def flush_buffer() -> None:
        if buffer:
            joined = " ".join(buffer).strip()
            if joined:
                paragraphs.append((current_title, joined))
            buffer.clear()

    for raw_line in lines:
        stripped = raw_line.strip()
        heading_match = _MD_HEADING_RE.match(stripped)
        if heading_match:
            level = len(heading_match.group(1))
            title_text = _strip_heading_markdown(heading_match.group(2))
            if level >= 2 or not has_quotes:
                flush_buffer()
                current_title = title_text or current_title
                seen_slide_heading = True
            continue

        if stripped == "---" or stripped == "***" or stripped == "___":
            flush_buffer()
            continue

        if has_quotes:
            if stripped.startswith(">"):
                quote_body = stripped[1:].strip()
                quote_body = _LIST_PREFIX_RE.sub("", quote_body).strip()
                if quote_body:
                    buffer.append(quote_body)
                else:
                    flush_buffer()
            else:
                if not seen_slide_heading:
                    # Metadados iniciais antes do primeiro slide (Apresentador, Artigo, etc.)
                    continue
                flush_buffer()
        else:
            if not stripped:
                flush_buffer()
            else:
                clean_line = _LIST_PREFIX_RE.sub("", stripped).strip()
                if clean_line:
                    buffer.append(clean_line)

    flush_buffer()
    return paragraphs


def parse_markdown_script(
    content: str,
    max_chars_per_line: int = 58,
    max_words_per_line: int = 10,
) -> tuple[list[ScriptWord], list[SubtitleLine], list[SlideSection]]:
    """Converte roteiro Markdown/Texto em palavras, linhas de legenda e slides."""
    paragraphs = _extract_paragraphs(content)
    if not paragraphs and content.strip():
        paragraphs = [("Roteiro", content.strip())]

    words: list[ScriptWord] = []
    lines: list[SubtitleLine] = []
    slides: list[SlideSection] = []

    slide_map: dict[str, int] = {}

    def finalize_line(
        line_words: list[ScriptWord], slide_idx: int, slide_title: str
    ) -> None:
        if not line_words:
            return
        line_idx = len(lines)
        for w in line_words:
            w.line_index = line_idx
        lines.append(
            SubtitleLine(
                index=line_idx,
                slide_index=slide_idx,
                slide_title=slide_title,
                words=list(line_words),
                start_word_idx=line_words[0].index,
                end_word_idx=line_words[-1].index,
            )
        )

    for slide_title, para_text in paragraphs:
        if slide_title not in slide_map:
            slide_idx = len(slides)
            slide_map[slide_title] = slide_idx
            slides.append(
                SlideSection(
                    index=slide_idx,
                    title=slide_title,
                    start_word_idx=len(words),
                    start_line_idx=len(lines),
                )
            )
        else:
            slide_idx = slide_map[slide_title]

        tokens = _tokenize_inline_markdown(para_text)
        if not tokens:
            continue

        current_line_words: list[ScriptWord] = []
        current_chars = 0

        for tok_text, tok_bold, tok_italic in tokens:
            norm = normalize_word(tok_text)
            if not norm:
                continue

            trailing = tok_text.rstrip("\"'”’)]}")
            last_ch = trailing[-1] if trailing else ""
            is_sentence_end = last_ch in _STRONG_PUNCT
            is_clause_pause = is_sentence_end or (last_ch in _MEDIUM_PUNCT)

            word_len = len(tok_text)
            projected_chars = (
                current_chars + (1 if current_line_words else 0) + word_len
            )
            if current_line_words and (
                projected_chars > max_chars_per_line
                or len(current_line_words) >= max_words_per_line
            ):
                finalize_line(current_line_words, slide_idx, slide_title)
                current_line_words.clear()
                current_chars = 0

            sw = ScriptWord(
                index=len(words),
                text=tok_text,
                norm=norm,
                bold=tok_bold,
                italic=tok_italic,
                syllables=count_syllables_pt(tok_text),
                slide_index=slide_idx,
                line_index=len(lines),
                end_of_sentence=is_sentence_end,
            )
            words.append(sw)
            current_line_words.append(sw)
            current_chars = (
                current_chars + (1 if len(current_line_words) > 1 else 0) + word_len
            )

            # Quebra antecipada em pontuação quando a linha já tem bom tamanho,
            # evitando cortar orações ao meio.
            if is_clause_pause and current_line_words:
                reached_soft_limit = (
                    current_chars >= int(max_chars_per_line * 0.55)
                    or len(current_line_words) >= max(4, int(max_words_per_line * 0.6))
                )
                if reached_soft_limit:
                    finalize_line(current_line_words, slide_idx, slide_title)
                    current_line_words.clear()
                    current_chars = 0

        finalize_line(current_line_words, slide_idx, slide_title)

    return words, lines, slides


class SmartScriptTracker:
    """Acompanha a posição no roteiro por reconhecimento de palavras e ritmo silábico."""

    def __init__(
        self,
        words: list[ScriptWord],
        lines: list[SubtitleLine],
        slides: list[SlideSection],
    ) -> None:
        self.words: list[ScriptWord] = []
        self.lines: list[SubtitleLine] = []
        self.slides: list[SlideSection] = []
        self.current_word_idx: int = 0
        self.partial_syllable_progress: float = 0.0
        self.word_voiced_seconds: float = 0.0
        self.last_matched_spoken_count: int = 0
        self.ignored_filler_last: str = ""
        self.last_heard_text: str = ""
        self.unmatched_streak: int = 0
        self.unmatched_on_current_word: int = 0
        self._recent_spoken: list[str] = []
        self._prev_utterance_tail: list[str] = []
        self._last_spoken_snapshot: list[str] = []
        self._token_pos_to_word_idx: dict[int, int] = {}
        self.load_script(words, lines, slides)

    def load_script(
        self,
        words: list[ScriptWord],
        lines: list[SubtitleLine],
        slides: list[SlideSection],
    ) -> None:
        self.words = words
        self.lines = lines
        self.slides = slides
        self.reset()

    def reset(self) -> None:
        self.current_word_idx = 0
        self.partial_syllable_progress = 0.0
        self.word_voiced_seconds = 0.0
        self.last_matched_spoken_count = 0
        self.ignored_filler_last = ""
        self.last_heard_text = ""
        self.unmatched_streak = 0
        self.unmatched_on_current_word = 0
        self._recent_spoken.clear()
        self._prev_utterance_tail.clear()
        self._last_spoken_snapshot.clear()
        self._token_pos_to_word_idx.clear()

    def set_word_index(self, idx: int) -> None:
        if not self.words:
            self.current_word_idx = 0
            self.partial_syllable_progress = 0.0
            self.word_voiced_seconds = 0.0
            self.unmatched_on_current_word = 0
            self.unmatched_streak = 0
            return
        self.current_word_idx = max(0, min(idx, len(self.words)))
        self.partial_syllable_progress = 0.0
        self.word_voiced_seconds = 0.0
        self.unmatched_on_current_word = 0
        self.unmatched_streak = 0
        self._prev_utterance_tail.clear()

    def jump_to_slide(self, slide_idx: int) -> None:
        if not self.slides:
            return
        clamped = max(0, min(slide_idx, len(self.slides) - 1))
        self.set_word_index(self.slides[clamped].start_word_idx)

    def step_words(self, delta: int) -> None:
        self.set_word_index(self.current_word_idx + delta)

    def step_lines(self, delta: int) -> None:
        if not self.lines or not self.words:
            return
        cur_line_idx = self._current_line_index()
        target_line_idx = max(0, min(cur_line_idx + delta, len(self.lines) - 1))
        self.set_word_index(self.lines[target_line_idx].start_word_idx)

    def _current_line_index(self) -> int:
        if not self.lines or not self.words:
            return 0
        if self.current_word_idx >= len(self.words):
            return len(self.lines) - 1
        return self.words[self.current_word_idx].line_index

    def _match_single_token(
        self,
        raw_token: str,
        lookahead: int = 10,
        prev_spoken: str = "",
        prev2_spoken: str = "",
    ) -> Optional[int]:
        norm_tok = normalize_word(raw_token)
        if not norm_tok or not self.words or self.current_word_idx >= len(self.words):
            return None

        cur_target = self.words[self.current_word_idx]
        is_short_or_func = (norm_tok in SHORT_FUNCTION_WORDS_PT) or (len(norm_tok) <= 3)

        # 1) dist == 0 (palavra atual): modo tolerante + esqueleto fonético + junção de palavra dividida
        cur_sim = word_similarity(norm_tok, cur_target.norm)
        if is_short_or_func:
            cur_min = 0.85 if len(cur_target.norm) <= 3 else 0.78
            comp_sim = (
                compound_word_similarity(prev_spoken, norm_tok, cur_target.norm)
                if len(cur_target.norm) >= 6
                else 0.0
            )
            if cur_sim >= cur_min or comp_sim >= 0.78:
                self.unmatched_streak = 0
                return self.current_word_idx
        else:
            skel_sim = (
                difflib.SequenceMatcher(
                    None,
                    phonetic_skeleton_pt(norm_tok),
                    phonetic_skeleton_pt(cur_target.norm),
                ).ratio()
                if len(cur_target.norm) >= 4
                else 0.0
            )
            comp_sim = compound_word_similarity(prev_spoken, norm_tok, cur_target.norm)
            if (
                (len(cur_target.norm) >= 4 and cur_sim >= 0.62)
                or (len(cur_target.norm) <= 3 and cur_sim >= 0.76)
                or skel_sim >= 0.74
                or comp_sim >= 0.70
            ):
                self.unmatched_streak = 0
                return self.current_word_idx

        # Crédito dinâmico de destrave: mantém janela aberta sem travar por unmatched_streak
        unlocked_dist = min(4, self.unmatched_on_current_word)
        short_unlocked_dist = unlocked_dist if self.unmatched_streak < 4 else 0

        # 2) Se for vício de linguagem e não destravou dist == 1, ignora sem contar crédito de erro
        if norm_tok in FILLER_WORDS_PT:
            can_match_filler_next = (
                short_unlocked_dist >= 1
                and (self.current_word_idx + 1) < len(self.words)
                and word_similarity(norm_tok, self.words[self.current_word_idx + 1].norm)
                >= 0.85
            )
            if not can_match_filler_next:
                self.ignored_filler_last = raw_token.strip()
                self.unmatched_streak += 1
                return None

        tech_pair_skipped = False
        if (self.current_word_idx + 2) < len(self.words):
            w0 = self.words[self.current_word_idx]
            w1 = self.words[self.current_word_idx + 1]
            tech_pair_skipped = is_foreign_or_tech_token(
                w0.text, w0.norm
            ) and is_foreign_or_tech_token(w1.text, w1.norm)

        # 3) Palavras curtas/funcionais não saltam palavras de conteúdo, salvo crédito/termo técnico
        if is_short_or_func:
            if (self.current_word_idx + 1) < len(self.words):
                next_target = self.words[self.current_word_idx + 1]
                next_sim = word_similarity(norm_tok, next_target.norm)
                next_min = (
                    0.75
                    if short_unlocked_dist >= 1
                    else (0.85 if len(next_target.norm) <= 3 else 0.78)
                )
                cur_skippable = (
                    short_unlocked_dist >= 1
                    or not cur_target.norm.isalpha()
                    or is_foreign_or_tech_token(cur_target.text, cur_target.norm)
                )
                if cur_skippable and next_sim >= next_min:
                    self.unmatched_streak = 0
                    return self.current_word_idx + 1

            if (self.current_word_idx + 2) < len(self.words) and (
                short_unlocked_dist >= 2 or tech_pair_skipped
            ):
                w2 = self.words[self.current_word_idx + 2]
                w2_sim = word_similarity(norm_tok, w2.norm)
                w2_min = (
                    0.75
                    if short_unlocked_dist >= 2
                    else (0.85 if len(w2.norm) <= 3 else 0.78)
                )
                if w2_sim >= w2_min:
                    self.unmatched_streak = 0
                    return self.current_word_idx + 2

            self.unmatched_streak += 1
            self.unmatched_on_current_word += 1
            return None

        # 4) Janela de busca assimétrica para palavras de conteúdo
        window_end = min(len(self.words), self.current_word_idx + lookahead + 1)
        best_idx: Optional[int] = None
        best_score = -1.0

        cur_is_tech_or_num = (not cur_target.norm.isalpha()) or is_foreign_or_tech_token(
            cur_target.text, cur_target.norm
        )

        for idx in range(self.current_word_idx + 1, window_end):
            dist = idx - self.current_word_idx
            target = self.words[idx]
            sim = word_similarity(norm_tok, target.norm)

            bigram_ok = False
            trigram_ok = False
            ngram_bonus = 0.0

            if prev_spoken and idx > 0:
                prev_target = self.words[idx - 1]
                prev_sim = word_similarity(prev_spoken, prev_target.norm)
                avg2 = (sim + prev_sim) * 0.5
                if (
                    prev_sim >= 0.75
                    and sim >= 0.72
                    and avg2 >= 0.80
                    and (len(target.norm) >= 4 or len(prev_target.norm) >= 4)
                ):
                    bigram_ok = True
                    ngram_bonus = 0.35

                if prev2_spoken and idx >= 2:
                    prev2_target = self.words[idx - 2]
                    prev2_sim = word_similarity(prev2_spoken, prev2_target.norm)
                    avg3 = (prev2_sim + prev_sim + sim) / 3.0
                    if (
                        prev2_sim >= 0.75
                        and prev_sim >= 0.75
                        and sim >= 0.75
                        and avg3 >= 0.82
                    ):
                        trigram_ok = True
                        ngram_bonus = 0.55

            if dist == 1:
                if unlocked_dist >= 1 or cur_is_tech_or_num:
                    valid = sim >= 0.66 or bigram_ok
                else:
                    valid = sim >= 0.72 or bigram_ok
            elif dist == 2:
                if unlocked_dist >= 1 or tech_pair_skipped:
                    valid = sim >= 0.68 or bigram_ok
                else:
                    valid = sim >= 0.75 or bigram_ok
            elif dist == 3:
                valid = (
                    (len(norm_tok) >= 4 and len(target.norm) >= 4 and sim >= 0.78)
                    or (unlocked_dist >= 1 and sim >= 0.72)
                    or bigram_ok
                    or trigram_ok
                )
            elif dist == 4:
                valid = (
                    (len(norm_tok) >= 5 and len(target.norm) >= 5 and sim >= 0.82)
                    or (unlocked_dist >= 2 and sim >= 0.75)
                    or bigram_ok
                    or trigram_ok
                )
            elif dist <= 6:
                valid = (
                    (
                        len(norm_tok) >= 6
                        and len(target.norm) >= 6
                        and sim >= 0.86
                        and unlocked_dist >= 2
                    )
                    or bigram_ok
                    or trigram_ok
                )
            else:
                valid = trigram_ok or (bigram_ok and unlocked_dist >= 3)

            if not valid:
                continue

            score = sim + ngram_bonus - (0.025 * dist)
            if score > best_score:
                best_score = score
                best_idx = idx

        if best_idx is not None:
            self.unmatched_streak = 0
        else:
            self.unmatched_streak += 1
            self.unmatched_on_current_word += 1
        return best_idx

    def process_spoken_words(
        self, spoken_tokens: list[str], lookahead: int = 10, is_final: bool = False
    ) -> dict:
        """Processa tokens recentes de STT evitando duplo avanço e travamentos."""
        flat_tokens: list[str] = []
        for item in spoken_tokens:
            for part in str(item).split():
                if normalize_word(part):
                    flat_tokens.append(part)

        if flat_tokens:
            self.last_heard_text = " ".join(flat_tokens[-5:])

        prev_len = len(self._last_spoken_snapshot)
        if len(flat_tokens) < prev_len:
            self._last_spoken_snapshot.clear()
            self._token_pos_to_word_idx.clear()
            prev_len = 0

        if prev_len == 0:
            indices_to_process = list(range(len(flat_tokens)))
        else:
            indices_to_process = []
            last_prev_pos = prev_len - 1
            if (
                last_prev_pos < len(flat_tokens)
                and flat_tokens[last_prev_pos] != self._last_spoken_snapshot[last_prev_pos]
                and last_prev_pos not in self._token_pos_to_word_idx
            ):
                indices_to_process.append(last_prev_pos)
            indices_to_process.extend(range(prev_len, len(flat_tokens)))

        advanced_words = 0
        position_changed = False

        for tok_pos in indices_to_process:
            tok = flat_tokens[tok_pos]
            if tok_pos >= 2:
                prev_spoken = normalize_word(flat_tokens[tok_pos - 1])
                prev2_spoken = normalize_word(flat_tokens[tok_pos - 2])
            elif tok_pos == 1:
                prev_spoken = normalize_word(flat_tokens[0])
                prev2_spoken = (
                    self._prev_utterance_tail[-1] if self._prev_utterance_tail else ""
                )
            else:
                prev_spoken = (
                    self._prev_utterance_tail[-1]
                    if len(self._prev_utterance_tail) >= 1
                    else ""
                )
                prev2_spoken = (
                    self._prev_utterance_tail[-2]
                    if len(self._prev_utterance_tail) >= 2
                    else ""
                )

            matched_idx = self._match_single_token(
                tok,
                lookahead=lookahead,
                prev_spoken=prev_spoken,
                prev2_spoken=prev2_spoken,
            )
            if matched_idx is not None and matched_idx >= self.current_word_idx:
                self._token_pos_to_word_idx[tok_pos] = matched_idx
                next_idx = min(len(self.words), matched_idx + 1)
                delta = next_idx - self.current_word_idx
                if delta > 0:
                    advanced_words += delta
                    position_changed = True
                self.current_word_idx = next_idx
                self.partial_syllable_progress = 0.0
                self.word_voiced_seconds = 0.0
                self.unmatched_on_current_word = 0

        if is_final:
            if flat_tokens:
                self._prev_utterance_tail = [normalize_word(t) for t in flat_tokens[-2:]]
            self._last_spoken_snapshot.clear()
            self._token_pos_to_word_idx.clear()
            self.last_matched_spoken_count = 0
        else:
            self._last_spoken_snapshot = list(flat_tokens)
            self.last_matched_spoken_count = len(flat_tokens)

        return {
            "advanced_words": advanced_words,
            "position_changed": position_changed,
            "current_word_idx": self.current_word_idx,
            "ignored_filler": self.ignored_filler_last,
            "heard_text": self.last_heard_text,
            "unmatched_streak": self.unmatched_streak,
        }

    def advance_by_syllable_energy(
        self,
        syllable_delta: float,
        is_silence_pause: bool,
        speed_multiplier: float = 1.0,
    ) -> bool:
        """Avança o roteiro pelo ritmo silábico da fala e micro-pausas."""
        if not self.words or self.current_word_idx >= len(self.words):
            return False

        moved = False
        self.partial_syllable_progress += max(0.0, syllable_delta) * speed_multiplier

        while self.current_word_idx < len(self.words):
            cur_word = self.words[self.current_word_idx]
            required = cur_word.syllables
            if cur_word.end_of_sentence and not is_silence_pause:
                required *= 1.15

            if self.partial_syllable_progress >= required:
                self.partial_syllable_progress -= required
                self.current_word_idx += 1
                self.word_voiced_seconds = 0.0
                self.unmatched_on_current_word = 0
                moved = True
            else:
                break

        return moved

    def advance_on_unrecognized_speech(
        self, dt_voiced: float, speed_multiplier: float = 1.0
    ) -> bool:
        """Destrava 1 palavra por vez na leitura, parando automaticamente em improviso."""
        if not self.words or self.current_word_idx >= len(self.words):
            return False
        if self.unmatched_streak >= 4:
            return False

        self.word_voiced_seconds += max(0.0, dt_voiced) * speed_multiplier
        cur_word = self.words[self.current_word_idx]
        if (
            is_foreign_or_tech_token(cur_word.text, cur_word.norm)
            or len(cur_word.norm) <= 3
            or not cur_word.norm.isalpha()
        ):
            timeout = 0.38
        else:
            timeout = max(0.65, min(1.05, cur_word.syllables * 0.24))

        if self.word_voiced_seconds >= timeout:
            self.current_word_idx += 1
            self.word_voiced_seconds = 0.0
            self.partial_syllable_progress = 0.0
            self.unmatched_on_current_word += 1
            return True
        return False

    def get_display_state(self) -> dict:
        """Retorna as linhas de contexto e karaokê para renderização confortável no HUD."""
        total_words = len(self.words)
        if total_words == 0 or not self.lines:
            return {
                "prev_line": None,
                "line_1": None,
                "line_2": None,
                "line_3": None,
                "active_pos_in_line_1": -1,
                "completed": True,
                "slide_index": 0,
                "slide_title": "Sem roteiro",
                "progress_pct": 0.0,
                "current_word_idx": 0,
                "total_words": 0,
                "ignored_filler": self.ignored_filler_last,
            }

        completed = self.current_word_idx >= total_words
        if completed:
            last_idx = len(self.lines) - 1
            last_line = self.lines[last_idx]
            prev_line = self.lines[last_idx - 1] if last_idx > 0 else None
            return {
                "prev_line": prev_line,
                "line_1": last_line,
                "line_2": None,
                "line_3": None,
                "active_pos_in_line_1": len(last_line.words),
                "completed": True,
                "slide_index": last_line.slide_index,
                "slide_title": last_line.slide_title,
                "progress_pct": 100.0,
                "current_word_idx": total_words,
                "total_words": total_words,
                "ignored_filler": self.ignored_filler_last,
            }

        cur_word = self.words[self.current_word_idx]
        line_idx = cur_word.line_index
        prev_line = self.lines[line_idx - 1] if line_idx > 0 else None
        line_1 = self.lines[line_idx]
        active_pos = self.current_word_idx - line_1.start_word_idx
        line_2 = self.lines[line_idx + 1] if (line_idx + 1) < len(self.lines) else None
        line_3 = self.lines[line_idx + 2] if (line_idx + 2) < len(self.lines) else None
        progress_pct = round((self.current_word_idx / total_words) * 100.0, 1)

        return {
            "prev_line": prev_line,
            "line_1": line_1,
            "line_2": line_2,
            "line_3": line_3,
            "active_pos_in_line_1": active_pos,
            "completed": False,
            "slide_index": line_1.slide_index,
            "slide_title": line_1.slide_title,
            "progress_pct": progress_pct,
            "current_word_idx": self.current_word_idx,
            "total_words": total_words,
            "ignored_filler": self.ignored_filler_last,
        }
