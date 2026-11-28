"""Motor TechMind Wealth: ElevenLabs/Edge TTS, FFmpeg e legendas ASS."""
import argparse
import base64
import urllib.request
import urllib.error
import asyncio
import json
import hashlib
import os
import time
import re
import shutil
import subprocess
from pathlib import Path

from motor_capa import gerar_capa
from configuracao import carregar_configuracao, resolver_projeto
from publicacao import resolver_nome_final

import edge_tts
from aiohttp import ClientError

HERE = Path(__file__).resolve().parent

def show_progress(done, total, stage):
    """Exibe progresso por etapas concluidas, sem estimar tempo de rede."""
    percent = min(100, round(100 * done / total))
    filled = min(30, round(30 * done / total))
    bar = "#" * filled + "-" * (30 - filled)
    print(f"[{bar}] {percent:3d}% | {stage}", flush=True)


def run(command, cwd=HERE):
    subprocess.run([str(x) for x in command], check=True, cwd=cwd)

async def synthesize(text, voice, rate, output):
    """Gera audio e coleta tempos reais de cada palavra do Edge TTS."""
    percentage = round((rate - 1.0) * 100)
    events = []
    with output.open('wb') as audio_file:
        async for chunk in edge_tts.Communicate(
            text=text, voice=voice, rate=f"{percentage:+d}%"
        ).stream():
            if chunk['type'] == 'audio':
                audio_file.write(chunk['data'])
            elif chunk['type'] == 'WordBoundary':
                events.append({
                    'text': chunk['text'],
                    'start': chunk['offset'] / 10_000_000,
                    'duration': chunk['duration'] / 10_000_000,
                })
    return events


def load_local_env():
    """Carrega ELEVENLABS_API_KEY de Automacao/.env sem dependencias externas."""
    if os.environ.get('ELEVENLABS_API_KEY', '').strip():
        return
    env_file = HERE / '.env'
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, value = line.split('=', 1)
        if name.strip() == 'ELEVENLABS_API_KEY':
            value = value.strip().strip('"').strip("'")
            if value:
                os.environ['ELEVENLABS_API_KEY'] = value
            return


def elevenlabs_request(endpoint, payload=None, method=None):
    """Requisicao HTTPS sem gravar nem imprimir a chave da API."""
    load_local_env()
    key = os.environ.get('ELEVENLABS_API_KEY', '').strip()
    if not key:
        raise RuntimeError('Configure ELEVENLABS_API_KEY no arquivo Automacao/.env ou no ambiente.')
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(
        'https://api.elevenlabs.io/v1/' + endpoint.lstrip('/'),
        data=data,
        method=method or ('POST' if data is not None else 'GET'),
        headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'application/json'},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode('utf-8', errors='replace')[:500]
        raise RuntimeError(f'ElevenLabs HTTP {exc.code}: {body}') from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f'Falha de rede ElevenLabs: {exc.reason}') from None


def elevenlabs_words(text, alignment):
    """Agrupa tempos de caracteres do ElevenLabs em palavras, sem estimar intervalos."""
    chars = alignment.get('characters', [])
    starts = alignment.get('character_start_times_seconds', [])
    ends = alignment.get('character_end_times_seconds', [])
    if not (len(chars) == len(starts) == len(ends)):
        raise RuntimeError('ElevenLabs retornou alinhamento incompleto.')
    result = []
    current = []
    for char, start, end in zip(chars, starts, ends):
        if char.isspace():
            if current:
                result.append({'text': ''.join(c[0] for c in current),
                               'start': float(current[0][1]),
                               'duration': max(0.01, float(current[-1][2]) - float(current[0][1]))})
                current = []
        else:
            current.append((char, start, end))
    if current:
        result.append({'text': ''.join(c[0] for c in current),
                       'start': float(current[0][1]),
                       'duration': max(0.01, float(current[-1][2]) - float(current[0][1]))})
    if not result:
        raise RuntimeError('ElevenLabs nao retornou tempos de palavras; renderizacao interrompida.')
    return result


def synthesize_elevenlabs(text, voice_id, rate, output, audio_cfg):
    """Sintese com tempos de caracteres; velocidade aplicada pela propria API."""
    if not voice_id:
        raise RuntimeError('Configure audio.elevenlabs.voz_id ou use --elevenlabs-voz ID.')
    settings = dict(audio_cfg.get('elevenlabs', {}).get('voice_settings', {}))
    settings['speed'] = rate
    model = audio_cfg.get('elevenlabs', {}).get('modelo', 'eleven_multilingual_v2')
    response = elevenlabs_request(
        f'text-to-speech/{voice_id}/with-timestamps',
        {'text': text, 'model_id': model, 'voice_settings': settings,
         'output_format': 'mp3_44100_128'},
    )
    audio = response.get('audio_base64')
    alignment = response.get('alignment') or response.get('normalized_alignment')
    if not audio or not alignment:
        raise RuntimeError('ElevenLabs nao retornou audio e alinhamento; verifique o modelo e sua conta.')
    output.write_bytes(base64.b64decode(audio, validate=True))
    return elevenlabs_words(text, alignment)


def ass_time(seconds):
    centiseconds = max(0, round(seconds * 100))
    hours, remaining = divmod(centiseconds, 360000)
    minutes, remaining = divmod(remaining, 6000)
    secs, cs = divmod(remaining, 100)
    return f'{hours}:{minutes:02}:{secs:02}.{cs:02}'


def ass_color(hex_color):
    value = hex_color.lstrip('#')
    if len(value) != 6:
        raise ValueError(f'Cor invalida: {hex_color}')
    return '&H00' + value[4:6] + value[2:4] + value[0:2] + '&'


def escape_ass(text):
    return text.replace('\\', '').replace('{', '(').replace('}', ')').replace('\\n', ' ')


def subtitle_groups(words, max_words):
    """Blocos de palavras com intervalos obtidos da propria sintese."""
    groups = []
    current = []
    for word in words:
        current.append(word)
        if len(current) >= max_words or re.search(r'[.!?;:]$', word['text'].strip()):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def write_ass(path, subtitle_events, cfg, width, height):
    """Gera faixas ASS sem sobreposicao, com quebra legivel e tempos reais da sintese."""
    from PIL import ImageFont

    path = Path(path)
    blue = ass_color(cfg.get('cor_fundo_animada', '#123B70'))
    white = ass_color('#FFFFFF')
    size = max(20, round(float(cfg.get('tamanho_fonte', 62)) * width / 1080))
    position = float(cfg.get('posicao_vertical', 0.72))
    if not .15 <= position <= .90:
        raise ValueError('legendas.posicao_vertical deve estar entre 0.15 e 0.90')
    font_path = cfg.get('arquivo_fonte', 'C:/Windows/Fonts/arialbd.ttf')
    try:
        font = ImageFont.truetype(font_path, size)
    except OSError:
        font = ImageFont.truetype('DejaVuSans-Bold.ttf', size)

    def measure(value):
        return float(font.getlength(value))

    max_width = width * float(cfg.get('largura_maxima', .86))
    max_words = max(1, int(cfg.get('palavras_por_bloco', 7)))
    min_scale = float(cfg.get('escala_minima_texto', .88))
    if not .5 <= min_scale <= 1.0 or not .5 <= max_width / width <= .98:
        raise ValueError('Configuracao de largura/escala de legenda invalida')
    pad_x, pad_y = round(size * .48), round(size * .34)
    usable = max_width - 2 * pad_x
    font_name = cfg.get('nome_fonte', 'Arial')
    header = ('[Script Info]\nScriptType: v4.00+\n'
              f'PlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n'
              'ScaledBorderAndShadow: yes\n\n[V4+ Styles]\n'
              'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, '
              'OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, '
              'ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, '
              'Alignment, MarginL, MarginR, MarginV, Encoding\n'
              f'Style: Default,{font_name},{size},{white},{white},&H00000000&,&H00000000&,'
              '-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n\n'
              '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n')

    def fit_lines(tokens):
        """Encontra 1 ou 2 linhas sem reduzir a fonte abaixo do limite."""
        joined = ' '.join(tokens)
        options = [[joined]]
        for cut in range(1, len(tokens)):
            options.append([' '.join(tokens[:cut]), ' '.join(tokens[cut:])])
        feasible = [lines for lines in options
                    if max(measure(line) for line in lines) <= usable / min_scale]
        if not feasible:
            return None
        return min(feasible, key=lambda lines: (
            len(lines), max(measure(line) for line in lines),
            abs(measure(lines[0]) - measure(lines[-1]))))

    def groups_for_scene(words):
        """Divide por frases antes de otimizar blocos, sem misturar sentencas."""
        items = [w for w in words if w['text'].strip()]
        if not items:
            return []
        settings = cfg.get('processamento_legendas', {})
        semantic = bool(settings.get('divisao_semantica', True))
        weak_endings = {'a', 'as', 'o', 'os', 'de', 'do', 'da', 'dos', 'das',
                        'em', 'no', 'na', 'nos', 'nas', 'para', 'por', 'pela',
                        'pelo', 'pelas', 'pelos', 'com', 'sem', 'que', 'e',
                        'ou', 'ao', 'aos', 'um', 'uma', 'uns', 'umas'}
        # Uma pontuacao de fim de frase constitui uma fronteira obrigatoria.
        # Isso evita "decisoes Ao mesmo" dentro da mesma faixa.
        sentences = []
        current = []
        for word in items:
            current.append(word)
            if semantic and re.search(r'[.!?;:]$', word['text'].strip()):
                sentences.append(current)
                current = []
        if current:
            sentences.append(current)
        if not semantic:
            sentences = [items]
        groups = []
        for sentence in sentences:
            n = len(sentence)
            best = [float('inf')] * (n + 1)
            next_cut = [None] * (n + 1)
            best[n] = 0.0
            for i in range(n - 1, -1, -1):
                for j in range(i + 1, min(n, i + max_words) + 1):
                    tokens = [w['text'].strip() for w in sentence[i:j]]
                    if fit_lines(tokens) is None:
                        break
                    last = re.sub(r'[^\wÀ-ÿ]', '', tokens[-1]).lower()
                    first_next = (re.sub(r'[^\wÀ-ÿ]', '', sentence[j]['text']).lower()
                                  if j < n else '')
                    # Evita conectivos soltos e blocos de uma palavra.
                    penalty = 1.0
                    if j < n:
                        penalty += 16.0 if last in weak_endings else 0.0
                        penalty += 5.0 if first_next in weak_endings else 0.0
                        penalty += 3.0 if len(tokens) <= 2 else 0.0
                        penalty -= 1.5 if re.search(r'[,;:]$', tokens[-1]) else 0.0
                    if j == n and len(tokens) == 1 and i > 0:
                        penalty += 6.0
                    # Equilibra tamanho dos blocos sem sacrificar a semantica.
                    penalty += 0.08 * (max_words - len(tokens)) ** 2
                    cost = penalty + best[j]
                    if cost < best[i]:
                        best[i], next_cut[i] = cost, j
            i = 0
            while i < n:
                j = next_cut[i] or min(n, i + max_words)
                groups.append(sentence[i:j])
                i = j
        return groups

    def rounded_rect(w, h, radius):
        r = min(radius, w / 2, h / 2)
        k = .55228475 * r
        def n(x):
            return str(round(x, 2))
        return ('m '+n(r)+' 0 l '+n(w-r)+' 0 '
                'b '+n(w-r+k)+' 0 '+n(w)+' '+n(r-k)+' '+n(w)+' '+n(r)+' '
                'l '+n(w)+' '+n(h-r)+' '
                'b '+n(w)+' '+n(h-r+k)+' '+n(w-r+k)+' '+n(h)+' '+n(w-r)+' '+n(h)+' '
                'l '+n(r)+' '+n(h)+' '
                'b '+n(r-k)+' '+n(h)+' 0 '+n(h-r+k)+' 0 '+n(h-r)+' '
                'l 0 '+n(r)+' '
                'b 0 '+n(r-k)+' '+n(r-k)+' 0 '+n(r)+' 0 c')

    # Primeiro calcula TODOS os blocos; depois limita o fim pelo inicio seguinte.
    blocks = []
    for event in subtitle_events:
        offset = float(event['offset'])
        scene_end = offset + float(event['target'])
        for group in groups_for_scene(event['words']):
            start = max(0.0, offset + float(group[0]['start']))
            end = min(scene_end, offset + float(group[-1]['start']) +
                      float(group[-1]['duration']) + .06)
            if end > start:
                blocks.append({'start': start, 'end': end,
                               'tokens': [w['text'].strip() for w in group]})
    # Desloca faixa azul e texto juntos; nao altera audio nem transicoes.
    delay = float(cfg.get('atraso_exibicao_segundos', 0.0))
    if not -1.0 <= delay <= 1.0:
        raise ValueError('legendas.atraso_exibicao_segundos deve estar entre -1 e 1')
    if delay:
        for block in blocks:
            block['start'] = max(0.0, block['start'] + delay)
            block['end'] = max(0.0, block['end'] + delay)
    blocks.sort(key=lambda block: block['start'])
    for i in range(len(blocks) - 1):
        # 20 ms entre blocos para evitar sobreposicao apos arredondar centesimos.
        blocks[i]['end'] = min(blocks[i]['end'], blocks[i + 1]['start'] - .02)

    lines = [header]
    for block in blocks:
        start, end = block['start'], block['end']
        if end - start < .08:
            continue
        display_tokens = list(block['tokens'])
        if cfg.get('processamento_legendas', {}).get('remover_ponto_final', True):
            display_tokens = [re.sub(r'(?<!\d)\.(?!\d)', '', token) for token in display_tokens]
        if not any(token.strip() for token in display_tokens):
            continue
        text_lines = fit_lines(display_tokens)
        if text_lines is None:
            # Palavra excepcionalmente longa: reduz somente ate a largura disponivel.
            text_lines = [' '.join(display_tokens)]
        widest = max(measure(line) for line in text_lines)
        scale = min(1.0, usable / max(1.0, widest))
        line_height = size * 1.18 * scale
        banner_w = min(max_width, widest * scale + 2 * pad_x)
        banner_h = len(text_lines) * line_height + 2 * pad_y
        x = (width - banner_w) / 2
        y = height * position - banner_h / 2
        shape = rounded_rect(banner_w, banner_h, round(size * .38))
        bg = (r'{\an7\pos(' + f'{round(x)},{round(y)}' + r')\1c' + blue +
              r'\bord0\shad0\p1}' + shape + r'{\p0}')
        sentence = r'\N'.join(escape_ass(line) for line in text_lines)
        cx, cy = round(width / 2), round(y + banner_h / 2)
        base_scale = round(100 * scale)
        # A faixa e o texto devem entrar e sair no mesmo quadro.
        # Antes, o texto usava \fad, mas o fundo nao: isso criava
        # instantes em que apenas a faixa azul aparecia.
        effect = (r'{\an5\pos(' + f'{cx},{cy}' + r')'
                  + rf'\fscx{base_scale}\fscy{base_scale}\1c{white}' + '}')
        for layer, content in ((0, bg), (1, effect + sentence)):
            lines.append(f'Dialogue: {layer},{ass_time(start)},{ass_time(end)},'
                         f'Default,,0,0,0,,{content}\n')
    path.write_text(''.join(lines), encoding='utf-8-sig')
    print(f'Legendas: {sum(1 for line in lines if line.startswith("Dialogue: 1,"))} blocos sem sobreposicao', flush=True)

def probe_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True
    )
    return float(result.stdout.strip())


def speed_filter(factor):
    parts = []
    while factor > 2.0:
        parts.append("atempo=2.0")
        factor /= 2.0
    while factor < 0.5:
        parts.append("atempo=0.5")
        factor /= 0.5
    parts.append(f"atempo={factor:.7f}")
    return ",".join(parts)


def voice_with_retry(text, voice, rate, raw, attempts=3):
    """Repete falhas transitorias, sem deixar MP3 parcial no disco."""
    for attempt in range(1, attempts + 1):
        raw.unlink(missing_ok=True)
        try:
            words = asyncio.run(synthesize(text, voice, rate, raw))
            if not raw.is_file() or raw.stat().st_size == 0:
                raise RuntimeError("Servico de voz retornou audio vazio")
            return words
        except (ClientError, TimeoutError, OSError, asyncio.TimeoutError) as exc:
            raw.unlink(missing_ok=True)
            if attempt == attempts:
                raise RuntimeError(
                    f"Falha de conexao com Edge TTS apos {attempts} tentativas. "
                    "Verifique internet, firewall/proxy e disponibilidade do servico."
                ) from exc
            delay = 3 * attempt
            print(f"Edge TTS indisponivel ({type(exc).__name__}). "
                  f"Tentativa {attempt}/{attempts}; aguardando {delay}s...", flush=True)
            time.sleep(delay)
        except Exception:
            raw.unlink(missing_ok=True)
            raise


def approximate_word_times(text, duration):
    """Estimativa proporcional para legendas quando Edge TTS omite WordBoundary."""
    tokens = re.findall(r"\S+", text)
    if not tokens:
        return []
    duration = max(0.05, float(duration))
    weights = [max(1, len(re.sub(r"[^\w]", "", token))) +
               (2 if re.search(r"[.!?;:]$", token) else 0) for token in tokens]
    unit = duration / sum(weights)
    cursor = 0.0
    result = []
    for token, weight in zip(tokens, weights):
        span = unit * weight
        result.append({"text": token, "start": cursor, "duration": span})
        cursor += span
    return result



def detect_silences(audio_path, minimum, threshold):
    """Encontra silencios no audio usando FFmpeg; tempos em segundos."""
    command = ['ffmpeg', '-hide_banner', '-nostats', '-i', str(audio_path),
               '-af', f'silencedetect=noise={threshold}dB:d={minimum}',
               '-f', 'null', '-']
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    starts = []
    silences = []
    for line in result.stderr.splitlines():
        start = re.search(r'silence_start:\s*([0-9.]+)', line)
        end = re.search(r'silence_end:\s*([0-9.]+)', line)
        if start:
            starts.append(float(start.group(1)))
        if end and starts:
            silences.append((starts.pop(0), float(end.group(1))))
    if starts:
        silences.append((starts[-1], probe_duration(audio_path)))
    return silences


def compact_silences(audio_path, output, words, cfg, volume, pause):
    """Reduz silencios longos sem acelerar fala e remapeia tempos das legendas."""
    original_duration = probe_duration(audio_path)
    max_pause = float(cfg.get('pausa_maxima_interna', 0.38))
    min_silence = float(cfg.get('silencio_minimo_detectar', 0.60))
    threshold = float(cfg.get('limiar_silencio_db', -42))
    if not 0.12 <= max_pause <= 2 or not 0.2 <= min_silence <= 3:
        raise ValueError('Configuracao de silencios fora dos limites permitidos')
    silences = detect_silences(audio_path, min_silence, threshold)
    cuts = []
    for start, end in silences:
        start, end = max(0., start), min(original_duration, end)
        if end - start <= max_pause:
            continue
        # Nunca corta perto de uma palavra identificada pelo Edge TTS.
        if words:
            overlapping = [w for w in words
                           if float(w['start']) < end + .08 and
                           float(w['start']) + float(w['duration']) > start - .08]
            if overlapping:
                continue
        # Mantem silencio natural antes e depois do trecho removido.
        left = max_pause / 2
        right = max_pause - left
        cuts.append((start + left, end - right))
    pieces = []
    cursor = 0.
    for start, end in cuts:
        if start > cursor + .001:
            pieces.append((cursor, start))
        cursor = end
    if cursor < original_duration - .001:
        pieces.append((cursor, original_duration))
    if not pieces:
        pieces = [(0., original_duration)]
    # A concatenacao usa amostras de audio, preservando a velocidade da voz.
    filters = []
    for i, (start, end) in enumerate(pieces):
        filters.append(f'[0:a]atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS[a{i}]')
    labels = ''.join(f'[a{i}]' for i in range(len(pieces)))
    filters.append(f'{labels}concat=n={len(pieces)}:v=0:a=1,volume={volume},'
                   f'apad=pad_dur={pause:.4f}[aout]')
    run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', audio_path,
         '-filter_complex', ';'.join(filters), '-map', '[aout]',
         '-c:a', 'aac', '-b:a', '192k', output])
    adjusted = []
    for word in words:
        word = dict(word)
        t = float(word['start'])
        removed = sum(max(0., min(t, end) - start) for start, end in cuts)
        word['start'] = max(0., t - removed)
        adjusted.append(word)
    return adjusted, sum(end - start for start, end in cuts)


def make_voice(scene, index, audio_cfg, temp):
    language = audio_cfg['idioma']
    provider = audio_cfg.get('provedor', 'edge').lower()
    if provider == 'elevenlabs':
        voice = audio_cfg.get('elevenlabs', {}).get('voz_id', '')
    elif provider == 'edge':
        voice = audio_cfg['vozes'][language][audio_cfg['voz']]
    else:
        raise ValueError(f'Provedor TTS desconhecido: {provider}')
    text = scene.get('narracao', {}).get(language, '').strip()
    # A pontuacao original permanece no TTS para orientar a prosodia.
    # Apenas a exibicao das legendas pode ocultar pontos finais.
    if not text:
        raise ValueError(f'Cena {index}: falta narracao.{language} no manifest.json')
    rate = float(audio_cfg.get('velocidade_narracao', 1.0))
    volume = float(audio_cfg.get('volume_narracao', 1.0))
    if rate <= 0 or volume < 0:
        raise ValueError('Velocidade deve ser > 0 e volume >= 0')
    raw = temp / f'voz_{index:02}.mp3'
    output = temp / f'voz_{index:02}.m4a'
    cache = temp / f'voz_{index:02}.cache.json'
    # A fala define o tempo real da cena. O roteiro deve ser adaptado antes
    # de executar este motor, caso se queira manter uma duracao-alvo exata.
    pause = float(audio_cfg.get('pausa_entre_cenas', 0.10))
    if not 0 <= pause <= 2:
        raise ValueError('audio.pausa_entre_cenas deve estar entre 0 e 2')
    signature = hashlib.sha256(json.dumps({
        'text': text, 'voice': voice, 'provider': provider, 'model': audio_cfg.get('elevenlabs', {}).get('modelo'), 'settings': audio_cfg.get('elevenlabs', {}).get('voice_settings'), 'rate': rate, 'volume': volume,
        'pause': pause, 'silence': {k: audio_cfg.get(k) for k in ('pausa_maxima_interna', 'silencio_minimo_detectar', 'limiar_silencio_db')}, 'version': 6
    }, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    if cache.is_file() and output.is_file() and output.stat().st_size > 0:
        try:
            saved = json.loads(cache.read_text(encoding='utf-8'))
            if saved.get('signature') == signature:
                duration = probe_duration(output)
                words = saved.get('words') or approximate_word_times(text, max(.1, duration-pause))
                print(f'Cena {index}: narracao reutilizada', flush=True)
                return output, words, duration
        except (ValueError, OSError, subprocess.CalledProcessError):
            pass
    cache.unlink(missing_ok=True)
    output.unlink(missing_ok=True)
    if provider == 'elevenlabs':
        words = synthesize_elevenlabs(text, voice, rate, raw, audio_cfg)
    else:
        words = voice_with_retry(text, voice, rate, raw)
    speech_duration = probe_duration(raw)
    if not words:
        print(f'Cena {index}: WordBoundary ausente; tempos aproximados', flush=True)
        words = approximate_word_times(text, speech_duration)
        # Sem tempos reais, nao comprimimos o audio para evitar legendas incorretas.
        duration = speech_duration + pause
        run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', raw,
             '-af', f'volume={volume},apad,atrim=duration={duration:.4f},asetpts=PTS-STARTPTS',
             '-c:a', 'aac', '-b:a', '192k', output])
    else:
        words, removed = compact_silences(raw, output, words, audio_cfg, volume, pause)
        print(f'Cena {index}: {removed:.2f}s de silencio removidos sem acelerar a voz', flush=True)
    duration = probe_duration(output)
    cache.write_text(json.dumps({'signature': signature, 'words': words},
                                ensure_ascii=False), encoding='utf-8')
    return output, words, duration


def media_input(source, fps):
    if source.suffix.lower() in ('.jpg', '.jpeg', '.png'):
        return ['-loop', '1', '-framerate', str(fps), '-i', source]
    return ['-stream_loop', '-1', '-i', source]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--perfil', default='techmind_wealth')
    parser.add_argument('--video', default='V001_3_Tecnologias_Trabalho')
    parser.add_argument('--width', type=int, default=1080)
    parser.add_argument('--fps', type=int, default=24)
    parser.add_argument('--elevenlabs-voz', metavar='ID',
                        help='Gera um video usando o ID de voz ElevenLabs escolhido.')
    parser.add_argument('--comparar-vozes', action='store_true',
                        help='Exporta Antonio e Donato separadamente, sem sobrescrever o video padrao.')
    parser.add_argument('--normalizar-brilho', action='store_true',
                        help='Normaliza moderadamente o brilho por cena usando relatorio_selecao_clipes.json.')
    parser.add_argument('--transicao-segundos', type=float, default=None,
                        help='Sobrescreve a duracao global da dissolucao (0 = corte direto). Padrao: config_global.json.')
    parser.add_argument('--sem-musica', action='store_true', help='Previa silenciosa do modo musical.')
    parser.add_argument(
        '--producao',
        choices=('curtos', 'completo', 'ambos'),
        default=None
    )
    parser.add_argument('--cena', type=int, default=None)
    args = parser.parse_args()

    producao_explicita = args.producao is not None

    if args.producao is None:
        args.producao = 'completo'
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise SystemExit('FFmpeg nao encontrado no PATH.')
    if args.width <= 0 or args.fps <= 0 or args.width % 2 or (args.width * 16 // 9) % 2:
        raise SystemExit('Largura deve ser par.')
    try:
        global_cfg = carregar_configuracao(args.perfil)
        project = resolver_projeto(args.perfil, args.video, cfg=global_cfg)
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
    manifest = json.loads((project / 'manifest.json').read_text(encoding='utf-8-sig'))
    if args.transicao_segundos is None:
        args.transicao_segundos = float(global_cfg.get('transicoes', {}).get('duracao_segundos', 0.20))
    if not 0.0 <= args.transicao_segundos <= 1.0:
        parser.error('--transicao-segundos deve estar entre 0 e 1.0')
    if args.cena is not None and args.producao != 'curtos':
        parser.error('--cena requer --producao curtos')
    if args.producao != 'completo' and manifest.get('modo') != 'musical':
        parser.error('Producao de curtos requer manifesto musical')
    if manifest.get('modo') == 'musical':
        from motor_musical import produzir_musical, render_musical

        if args.producao == 'completo' and not producao_explicita:
            render_musical(args, project, manifest, global_cfg, scene_sources)
        else:
            if args.sem_musica:
                parser.error('--sem-musica e uma previa legada; omita --producao')
            if args.cena is not None and not 1 <= args.cena <= len(manifest['cenas']):
                parser.error('--cena fora dos limites do manifesto')
            produzir_musical(args, project, manifest, global_cfg, scene_sources)
        return
    if args.elevenlabs_voz:
        global_cfg['audio']['provedor'] = 'elevenlabs'
        global_cfg['audio'].setdefault('elevenlabs', {})['voz_id'] = args.elevenlabs_voz
        render_video(args, project, manifest, global_cfg, 'ElevenLabs_' + re.sub(r'[^a-zA-Z0-9_-]', '', args.elevenlabs_voz)[:24])
        return
    if args.comparar_vozes:
        if global_cfg['audio'].get('provedor') == 'elevenlabs':
            raise SystemExit('Use --elevenlabs-voz ID para gerar somente a voz escolhida.')
        for nome, voice_id in global_cfg['audio']['vozes_teste'].items():
            config_teste = json.loads(json.dumps(global_cfg))
            config_teste['audio']['vozes'][config_teste['audio']['idioma']]['masculina'] = voice_id
            print(f'\n=== Experimento: {nome} ({voice_id}) ===', flush=True)
            render_video(args, project, manifest, config_teste, nome)
        return
    render_video(args, project, manifest, global_cfg)


def scene_sources(project, scene, index):
    """Aceita arquivo (legado) ou arquivos (lista), sem alterar os demais campos."""
    names = scene.get('arquivos')
    if names is None:
        names = [scene.get('arquivo')]
    if not isinstance(names, list) or not names or any(not isinstance(n, str) or not n.strip() for n in names):
        raise ValueError(f'Cena {index}: informe arquivo ou uma lista nao vazia em arquivos')
    base = (project / '02_Cenas' / scene['pasta']).resolve()
    sources = []
    for name in names:
        candidate = (base / name).resolve()
        if not candidate.is_relative_to(base):
            raise ValueError(f'Cena {index}: caminho de clipe fora da pasta da cena: {name}')
        if not candidate.is_file():
            raise FileNotFoundError(candidate)
        sources.append(candidate)
    return sources


def clip_frame_counts(duration, fps, count):
    """Distribui quadros entre clipes; evita cortes com segmentos de zero quadros."""
    frames = max(count, round(duration * fps))
    base, extra = divmod(frames, count)
    return [base + (1 if i < extra else 0) for i in range(count)]


def brightness_adjustments(project, scene_name, sources):
    """Calcula gamma moderado usando o relatorio tecnico, sem alterar os MP4 originais.

    Retorna gamma por clipe. A referencia e a mediana dos clipes da cena;
    correcoes limitadas evitam destruir contraste e cores.
    """
    import math
    from statistics import median

    report_path = project / 'relatorio_selecao_clipes.json'
    if not report_path.is_file():
        raise FileNotFoundError(
            f'Relatorio nao encontrado: {report_path}. '
            'Execute seletor_clipes.py antes de renderizar com normalizacao.'
        )
    report = json.loads(report_path.read_text(encoding='utf-8-sig'))
    if report.get('video') != project.name:
        raise ValueError('Relatorio de selecao pertence a outro projeto.')
    record = next((x for x in report.get('cenas', []) if x.get('cena') == scene_name), None)
    if record is None:
        raise ValueError(f'Cena {scene_name} nao encontrada no relatorio.')
    readings = {x['arquivo']: float(x['brilho_medio']) for x in record['clipes']}
    missing = [p.name for p in sources if p.name not in readings]
    if missing:
        raise ValueError(f'Clipes sem medicao em {scene_name}: {missing}. Atualize o relatorio.')
    levels = [readings[p.name] for p in sources]
    target = median(levels)
    gammas = []
    for level in levels:
        # gamma>1 clareia; gamma<1 escurece. Nao aplica compensacao ilimitada.
        normalized = max(0.02, min(0.98, level / 255.0))
        target_normalized = max(0.02, min(0.98, target / 255.0))
        gamma = math.log(normalized) / math.log(target_normalized)
        gamma = max(0.78, min(1.30, gamma))
        gammas.append(gamma)
    return gammas, target


def render_video(args, project, manifest, global_cfg, nome_teste=None):
    w, h = args.width, args.width * 16 // 9
    temp = project / '_temporarios' / nome_teste if nome_teste else project / '_temporarios'
    temp.mkdir(parents=True, exist_ok=True)
    dest = project / '06_Exportacao_Final'
    dest.mkdir(parents=True, exist_ok=True)
    outputs = []
    audio_outputs = []
    audio_cfg = global_cfg['audio']
    subtitle_cfg = global_cfg.get('legendas', {})
    subtitle_events = []
    elapsed = 0.0
    total_steps = len(manifest['cenas']) * 2 + 3
    completed_steps = 0
    show_progress(completed_steps, total_steps, 'Iniciando processamento')
    for index, scene in enumerate(manifest['cenas'], 1):
        sources = scene_sources(project, scene, index)
        mode = scene.get('enquadramento', global_cfg['enquadramento_padrao'])
        if mode not in ('crop', 'blur', 'hybrid'):
            raise ValueError(f'Enquadramento invalido: {mode}')
        fps = args.fps
        # Cada clipe recebe o MESMO ajuste no fundo e no primeiro plano.
        # A normalizacao e opt-in, preservando a renderizacao estavel por padrao.
        if args.normalizar_brilho:
            scene_name = sources[0].parent.name
            gammas, brightness_target = brightness_adjustments(project, scene_name, sources)
            print(f'Cena {index}: brilho alvo {brightness_target:.1f} | '
                  f'gamma por clipe {[round(g, 3) for g in gammas]}', flush=True)
        else:
            gammas = [1.0] * len(sources)

        def make_visual_graph(gamma):
            correction = f'eq=gamma={gamma:.6f},' if abs(gamma - 1.0) > 0.001 else ''
            if mode == 'crop':
                return (f'[0:v]fps={fps},{correction}scale={w}:{h}:'
                        f'force_original_aspect_ratio=increase,crop={w}:{h},'
                        f'setsar=1,format=yuv420p[v]')
            factor = float(scene.get('escala_hibrida', global_cfg.get('escala_hibrida', 1.65))) if mode == 'hybrid' else 1.0
            if not 1.0 <= factor <= 2.5:
                raise ValueError('escala_hibrida deve estar entre 1.0 e 2.5')
            fw, fh = int(w * factor) // 2 * 2, int(h * factor) // 2 * 2
            return (f'[0:v]fps={fps},{correction}split=2[base_bg][base_fg];'
                    f'[base_bg]scale={w}:{h}:force_original_aspect_ratio=increase,'
                    f'crop={w}:{h},boxblur=25:3[bg];'
                    f'[base_fg]scale={fw}:{fh}:force_original_aspect_ratio=decrease,'
                    f'setsar=1,format=yuva420p[fg];'
                    f'[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,'
                    f'format=yuv420p[v]')

        # Zoom progressivo discreto aplicado ao quadro final de cada cena.
        motion_cfg = global_cfg.get('movimento_visual', {})
        zoom_enabled = bool(motion_cfg.get('ativado', True))
        zoom_max = float(motion_cfg.get('zoom_maximo', 1.025))
        zoom_seconds = float(motion_cfg.get('duracao_rampa_segundos', 8.0))
        if not 1.0 <= zoom_max <= 1.10 or zoom_seconds <= 0:
            raise ValueError('movimento_visual: zoom_maximo ou duracao_rampa_segundos invalido')
        def graph_for_clip(gamma):
            graph = make_visual_graph(gamma)
            label = '[v]'
            if zoom_enabled and zoom_max > 1.0:
                increment = (zoom_max - 1.0) / (zoom_seconds * fps)
                graph += (f";[v]zoompan=z='min({zoom_max:.6f},1+on*{increment:.9f})':"
                          f'd=1:s={w}x{h}:fps={fps}[vzoom]')
                label = '[vzoom]'
            return graph, label

        print(f'Cena {index}: {mode} | alvo original {scene["duracao_alvo"]}s', flush=True)
        print(f'Gerando narracao IA da cena {index}', flush=True)
        voice_file, words, duration = make_voice(scene, index, audio_cfg, temp)
        audio_outputs.append(voice_file)
        completed_steps += 1
        show_progress(completed_steps, total_steps, f'Cena {index}: narracao pronta ({duration:.1f}s)')
        out = temp / f'cena_{index:02}.mp4'
        # Renderizar cenas no mesmo tempo do audio; o cache de voz e preservado.
        if len(sources) == 1:
            # Caminho antigo preservado para os manifests do V001.
            filter_graph, video_label = graph_for_clip(gammas[0])
            run(['ffmpeg','-hide_banner','-loglevel','error','-y',*media_input(sources[0], fps),'-t',f'{duration:.4f}','-filter_complex',filter_graph,
                 '-map',video_label,'-an','-c:v','libx264','-preset','ultrafast','-crf','24',
                 '-r',fps,'-pix_fmt','yuv420p',out])
        else:
            # Cada clipe recebe uma parcela dos quadros da cena. A duracao da
            # narracao permanece intocada, assim como os timestamps das legendas.
            counts = clip_frame_counts(duration, fps, len(sources))
            # Dissolucao opcional, sem alterar o total de quadros nem o audio.
            # Os clipes recebem quadros extras para compensar a sobreposicao.
            fade_frames = round(args.transicao_segundos * fps)
            if fade_frames and min(counts) <= fade_frames:
                raise ValueError(f'Cena {index}: transicao longa demais para os clipes')
            segments = []
            for clip_no, (source, frames) in enumerate(zip(sources, counts), 1):
                segment = temp / f'cena_{index:02}_clipe_{clip_no:02}.mp4'
                filter_graph, video_label = graph_for_clip(gammas[clip_no - 1])
                # Cada segmento exceto o ultimo precisa de quadros extras.
                output_frames = frames + (fade_frames if clip_no < len(sources) else 0)
                run(['ffmpeg','-hide_banner','-loglevel','error','-y',
                     *media_input(source, fps),
                     '-filter_complex',filter_graph, '-map',video_label,
                     '-frames:v',str(output_frames),'-an','-c:v','libx264',
                     '-preset','ultrafast','-crf','24','-r',fps,
                     '-pix_fmt','yuv420p',segment])
                segments.append(segment)
            if fade_frames:
                # xfade exige entradas com mesma resolucao, FPS e timebase.
                # O enquadramento ja padronizou resolucao e FPS.
                fade_duration = fade_frames / fps
                inputs = []
                for segment in segments:
                    inputs += ['-i', segment]
                filters = [f'[{i}:v]fps={fps},settb=AVTB,setpts=N/({fps}*TB),fps={fps},format=yuv420p[v{i}]'
                           for i in range(len(segments))]
                current = 'v0'
                elapsed_frames = counts[0]
                for i in range(1, len(segments)):
                    output_label = f'mix{i}'
                    offset = elapsed_frames / fps
                    filters.append(
                        f'[{current}][v{i}]xfade=transition=fade:'
                        f'duration={fade_duration:.9f}:offset={offset:.9f}[{output_label}]'
                    )
                    current = output_label
                    elapsed_frames += counts[i]
                run(['ffmpeg','-hide_banner','-loglevel','error','-y',
                     *inputs,'-filter_complex',';'.join(filters),'-map',f'[{current}]',
                     '-frames:v',str(sum(counts)),'-an','-c:v','libx264',
                     '-preset','ultrafast','-crf','24','-r',fps,
                     '-pix_fmt','yuv420p',out])
                print(f'Cena {index}: dissolucao de {fade_duration:.3f}s '
                      f'entre {len(sources)} clipes', flush=True)
            else:
                clip_list = temp / f'lista_clipes_{index:02}.txt'
                clip_list.write_text(''.join(
                    "file '" + str(segment.resolve()).replace('\\', '/') + "'\n"
                    for segment in segments), encoding='utf-8')
                run(['ffmpeg','-hide_banner','-loglevel','error','-y',
                     '-f','concat','-safe','0','-i',clip_list,
                     '-c','copy',out])
            print(f'Cena {index}: {len(sources)} clipes distribuidos em '
                  f'{sum(counts)} quadros ({fps} fps)', flush=True)
        outputs.append(out)
        completed_steps += 1
        show_progress(completed_steps, total_steps, f'Cena {index}: video pronto')
        subtitle_events.append({'offset': elapsed, 'target': duration, 'words': words})
        elapsed += duration
    concat = temp / 'lista.txt' 
    concat.write_text(
        ''.join(
            "file '" + str(path.resolve()).replace('\\', '/').replace("'", "'\\\\''") + "'\n"
            for path in outputs
        ),
        encoding='utf-8'
    )
    audio_concat = temp / 'lista_audio.txt'
    audio_concat.write_text(
        ''.join(
            "file '" + str(path.resolve()).replace('\\', '/').replace("'", "'\\\\''") + "'\n"
            for path in audio_outputs
        ),
        encoding='utf-8'
    )
    joined_video = temp / 'video_unido.mp4'
    joined_audio = temp / 'audio_unido.m4a'
    run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
         '-f', 'concat', '-safe', '0', '-i', concat, '-c', 'copy', joined_video])
    run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
         '-f', 'concat', '-safe', '0', '-i', audio_concat, '-c', 'copy', joined_audio])
    completed_steps += 1
    show_progress(completed_steps, total_steps, 'Video e audio concatenados')
    subtitles_enabled = bool(subtitle_cfg.get('ativadas', True))
    if subtitles_enabled:
        if not any(event['words'] for event in subtitle_events):
            raise RuntimeError('A voz nao retornou tempos de palavras para gerar legendas.')
        subtitle_file = temp / 'legendas.ass'
        write_ass(subtitle_file, subtitle_events, subtitle_cfg, w, h)
        print('Legendas sincronizadas geradas:', subtitle_file, flush=True)
    completed_steps += 1
    show_progress(completed_steps, total_steps, 'Legendas preparadas')
    suffix = f'_{nome_teste}' if nome_teste else ''
    if args.normalizar_brilho:
        suffix += '_brilho_padronizado'
    if args.transicao_segundos > 0:
        suffix += f'_transicao_{round(args.transicao_segundos * 1000):03d}ms'
    target = dest / (f'{global_cfg.get("canal", {}).get("prefixo", "TechMind_Wealth")}_{manifest.get("video", args.video)}_'
                     f'{"legendado" if subtitles_enabled else "narrado"}_{w}x{h}{suffix}.mp4')
    if not nome_teste:
        target = resolver_nome_final(dest, manifest, target)
    video_filter = ['-vf', 'ass=legendas.ass'] if subtitles_enabled else []
    run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
         '-i', joined_video, '-i', joined_audio,
         '-map', '0:v:0', '-map', '1:a:0', *video_filter,
         '-c:v', 'libx264' if subtitles_enabled else 'copy',
         '-preset', 'veryfast', '-crf', '22',
         '-c:a', 'aac', '-b:a', '192k',
         '-t', str(elapsed),
         '-movflags', '+faststart', target], cwd=temp if subtitles_enabled else HERE)
    if not nome_teste:
        gerar_capa(target, global_cfg)
    completed_steps += 1
    show_progress(completed_steps, total_steps, 'Exportacao final concluida')
    print('VIDEO GERADO:', target)
    if nome_teste:
        print('LEGENDA ASS DO TESTE:', subtitle_file if subtitles_enabled else 'desativada')
    print('ATENCAO: confira a sincronizacao com Whisper e as licencas antes de publicar.')

if __name__ == '__main__':
    main()
