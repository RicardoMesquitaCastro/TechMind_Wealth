"""Motor reutilizavel TechMind Wealth: FFmpeg, Edge TTS e legendas ASS."""
import argparse
import asyncio
import json
import hashlib
import os
import time
import re
import shutil
import subprocess
from pathlib import Path

import edge_tts
from aiohttp import ClientError

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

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
    """Uma faixa arredondada por bloco; palavras brancas com subida e pulso."""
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
    margin = round(width * .09)
    max_width = width - 2 * margin
    pad_x, pad_y = round(size * .48), round(size * .30)
    space = measure(' ')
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
    lines = [header]
    def dialogue(layer, start, end, content):
        if end - start >= .01:
            lines.append(f'Dialogue: {layer},{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{content}\n')
    def rounded_rect(w, h, radius):
        r = min(radius, w/2, h/2)
        k = .55228475*r
        def n(x): return str(round(x, 2))
        return ('m '+n(r)+' 0 l '+n(w-r)+' 0 '
                'b '+n(w-r+k)+' 0 '+n(w)+' '+n(r-k)+' '+n(w)+' '+n(r)+' '
                'l '+n(w)+' '+n(h-r)+' '
                'b '+n(w)+' '+n(h-r+k)+' '+n(w-r+k)+' '+n(h)+' '+n(w-r)+' '+n(h)+' '
                'l '+n(r)+' '+n(h)+' '
                'b '+n(r-k)+' '+n(h)+' 0 '+n(h-r+k)+' 0 '+n(h-r)+' '
                'l 0 '+n(r)+' '
                'b 0 '+n(r-k)+' '+n(r-k)+' 0 '+n(r)+' 0 c')
    for event in subtitle_events:
        words = event['words']
        max_words = max(1, int(cfg.get('palavras_por_bloco', 5)))
        groups, group = [], []
        for item in words:
            token = item['text'].strip()
            if not token:
                continue
            candidate = group + [item]
            line_width = sum(measure(x['text'].strip()) for x in candidate) + space * (len(candidate)-1) + 2*pad_x
            if group and (len(candidate) > max_words or line_width > max_width):
                groups.append(group)
                group = []
            group.append(item)
            if re.search(r'[.!?;:]$', token):
                groups.append(group)
                group = []
        if group:
            groups.append(group)
        for group in groups:
            tokens = [item['text'].strip() for item in group]
            widths = [measure(t) for t in tokens]
            total_text = sum(widths) + space*(len(widths)-1)
            # Evita cortes laterais em palavras excepcionalmente longas.
            scale = min(1., (max_width - 2*pad_x)/max(1.,total_text))
            banner_w = min(max_width, total_text*scale + 2*pad_x)
            banner_h = size*1.65
            x = (width-banner_w)/2
            y = height*position-banner_h/2
            group_start = max(0., event['offset']+float(group[0]['start']))
            group_end = min(event['offset']+event['target'],
                            event['offset']+float(group[-1]['start'])+float(group[-1]['duration'])+.08)
            if group_end <= group_start:
                continue
            shape = rounded_rect(banner_w, banner_h, round(size*.38))
            bg = (r'{\an7\pos('+f'{round(x)},{round(y)}'+r')\1c'+blue+
                  r'\bord0\shad0\p1}'+shape+r'{\p0}')
            dialogue(0, group_start, group_end, bg)
            cursor = x + (banner_w-total_text*scale)/2
            for item, token, token_w in zip(group, tokens, widths):
                start = max(group_start, event['offset']+float(item['start']))
                end = group_end
                cx = round(cursor + token_w*scale/2)
                cy = round(y+banner_h/2)
                rise = round(size*.23)
                up_ms = 140
                pulse_ms = 290
                # Todas as palavras permanecem brancas, inclusive durante o pulso.
                # Escala da fonte e ajustada ao espaco da faixa.
                base_scale = round(100*scale)
                peak_scale = round(base_scale*1.15)
                effect = (r'{\an5\move('+f'{cx},{cy+rise},{cx},{cy},0,{up_ms}'+r')'
                          f'\\fscx{base_scale}\\fscy{base_scale}\\1c{white}'
                          r'\t(0,'+str(up_ms)+f',\\fscx{peak_scale}\\fscy{peak_scale})'
                          r'\t('+str(up_ms)+','+str(pulse_ms)+f',\\fscx{base_scale}\\fscy{base_scale})'+'}')
                dialogue(1, start, end, effect+escape_ass(token))
                cursor += (token_w+space)*scale
    path.write_text(''.join(lines), encoding='utf-8-sig')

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


def make_voice(scene, index, audio_cfg, temp):
    language = audio_cfg['idioma']
    voice = audio_cfg['vozes'][language][audio_cfg['voz']]
    text = scene.get('narracao', {}).get(language, '').strip()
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
    pause = float(audio_cfg.get('pausa_entre_cenas', 0.30))
    if not 0 <= pause <= 2:
        raise ValueError('audio.pausa_entre_cenas deve estar entre 0 e 2')
    signature = hashlib.sha256(json.dumps({
        'text': text, 'voice': voice, 'rate': rate, 'volume': volume,
        'pause': pause, 'version': 3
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
    words = voice_with_retry(text, voice, rate, raw)
    speech_duration = probe_duration(raw)
    # Sem aceleracao forçada nem silencio ate duracao_alvo.
    duration = speech_duration + pause
    run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', raw,
         '-af', f'volume={volume},apad,atrim=duration={duration:.4f},asetpts=PTS-STARTPTS',
         '-c:a', 'aac', '-b:a', '192k', output])
    if not words:
        print(f'Cena {index}: WordBoundary ausente; tempos aproximados', flush=True)
        words = approximate_word_times(text, speech_duration)
    duration = probe_duration(output)
    cache.write_text(json.dumps({'signature': signature, 'words': words},
                                ensure_ascii=False), encoding='utf-8')
    return output, words, duration


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--video', default='V001_3_Tecnologias_Trabalho')
    parser.add_argument('--width', type=int, default=1080)
    parser.add_argument('--fps', type=int, default=24)
    args = parser.parse_args()
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise SystemExit('FFmpeg nao encontrado no PATH.')
    if args.width % 2:
        raise SystemExit('Largura deve ser par.')
    project = ROOT / '02_Videos' / args.video
    manifest = json.loads((project / 'manifest.json').read_text(encoding='utf-8-sig'))
    global_cfg = json.loads((HERE / 'config_global.json').read_text(encoding='utf-8'))
    w, h = args.width, args.width * 16 // 9
    temp = project / '_temporarios'
    temp.mkdir(parents=True, exist_ok=True)
    dest = project / '06_Exportacao_Final'
    dest.mkdir(parents=True, exist_ok=True)
    feather = int(global_cfg.get('suavizacao_borda_px', 120))
    if not 0 <= feather <= h // 4:
        raise ValueError('suavizacao_borda_px deve estar entre 0 e um quarto da altura.')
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
        src = project / '02_Cenas' / scene['pasta'] / scene['arquivo']
        if not src.is_file():
            raise FileNotFoundError(src)
        mode = scene.get('enquadramento', global_cfg['enquadramento_padrao'])
        if mode not in ('crop', 'blur', 'hybrid'):
            raise ValueError(f'Enquadramento invalido: {mode}')
        fps = args.fps
        # Em todos os modos, gera 1080x1920 sem distorcer proporcoes.
        background = (f'[0:v]fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase,'
                      f'crop={w}:{h},boxblur=25:3[bg];')
        if mode == 'crop':
            filter_graph = (f'[0:v]fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase,'
                            f'crop={w}:{h},setsar=1,format=yuv420p[v]')
        else:
            # hybrid amplia a imagem frontal conforme escala configuravel, mantendo fundo desfocado.
            factor = float(scene.get('escala_hibrida', global_cfg.get('escala_hibrida', 1.65))) if mode == 'hybrid' else 1.0
            if not 1.0 <= factor <= 2.5:
                raise ValueError('escala_hibrida deve estar entre 1.0 e 2.5')
            fw, fh = int(w * factor) // 2 * 2, int(h * factor) // 2 * 2
            # Mascara alfa progressiva nas bordas superior e inferior da imagem frontal.
            # A borda desaparece no fundo, sem linha horizontal abrupta.
            alpha = (f",format=yuva420p,geq=lum='lum(X\\,Y)':cb='cb(X\\,Y)':cr='cr(X\\,Y)':a='255*min(1\\,min(Y\\,H-1-Y)/{feather})'"
                     if feather else ',format=yuva420p')
            filter_graph = (background + f'[0:v]fps={fps},scale={fw}:{fh}:force_original_aspect_ratio=decrease,'
                            f'setsar=1{alpha}[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,'
                            f'format=yuv420p[v]')
        print(f'Cena {index}: {mode} | alvo original {scene["duracao_alvo"]}s', flush=True)
        print(f'Gerando narracao IA da cena {index}', flush=True)
        voice_file, words, duration = make_voice(scene, index, audio_cfg, temp)
        audio_outputs.append(voice_file)
        completed_steps += 1
        show_progress(completed_steps, total_steps, f'Cena {index}: narracao pronta ({duration:.1f}s)')
        out = temp / f'cena_{index:02}.mp4'
        # Renderizar cenas no mesmo tempo do audio; o cache de voz e preservado.
        run(['ffmpeg','-hide_banner','-loglevel','error','-y','-stream_loop','-1',
             '-i',src,'-t',f'{duration:.4f}','-filter_complex',filter_graph,
             '-map','[v]','-an','-c:v','libx264','-preset','veryfast','-crf','24',
             '-r',fps,'-pix_fmt','yuv420p',out])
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
    target = dest / (f'TechMind_Wealth_{manifest.get("video", args.video)}_'
                     f'{"legendado" if subtitles_enabled else "narrado"}_{w}x{h}.mp4')
    video_filter = ['-vf', 'ass=legendas.ass'] if subtitles_enabled else []
    run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
         '-i', joined_video, '-i', joined_audio,
         '-map', '0:v:0', '-map', '1:a:0', *video_filter,
         '-c:v', 'libx264' if subtitles_enabled else 'copy',
         '-preset', 'veryfast', '-crf', '22',
         '-c:a', 'aac', '-b:a', '192k',
         '-t', str(elapsed),
         '-movflags', '+faststart', target], cwd=temp if subtitles_enabled else HERE)
    completed_steps += 1
    show_progress(completed_steps, total_steps, 'Exportacao final concluida')
    print('VIDEO GERADO:', target)
    print('ATENCAO: verificar licencas antes de publicar.')

if __name__ == '__main__':
    main()
