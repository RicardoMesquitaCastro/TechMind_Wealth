#!/usr/bin/env python3
"""Analisador técnico e comparador visual de clipes do TechMind Wealth.

Dependências: Python 3.10+, ffmpeg e ffprobe no PATH. Não usa APIs nem altera MP4.
"""
import argparse
import json
import math
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from configuracao import PERFIL_PADRAO, resolver_projeto

SCENES_DIR = '02_Cenas'


def run(cmd):
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode('utf-8', errors='replace')[-1200:])
    return proc.stdout


def probe(path):
    data = json.loads(run(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                           '-of', 'json', str(path)]))
    streams = [s for s in data.get('streams', []) if s.get('codec_type') == 'video']
    if not streams:
        raise ValueError('Sem faixa de vídeo')
    s = streams[0]
    w, h = int(s['width']), int(s['height'])
    duration = float(s.get('duration') or data.get('format', {}).get('duration') or 0)
    return {'largura': w, 'altura': h, 'proporcao': round(w/h, 4),
            'duracao_s': round(duration, 3), 'codec': s.get('codec_name'),
            'tamanho_bytes': path.stat().st_size}


def sample_rgb(path, second, width=32, height=32):
    # Escala reduzida: avaliação aproximada, sem reconhecimento de objetos/pessoas.
    raw = run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-ss', str(second),
               '-i', str(path), '-frames:v', '1', '-vf', f'scale={width}:{height}',
               '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'])
    if len(raw) != width*height*3:
        raise ValueError('Não foi possível extrair quadro')
    pixels = [raw[i:i+3] for i in range(0, len(raw), 3)]
    lum = [0.2126*p[0] + 0.7152*p[1] + 0.0722*p[2] for p in pixels]
    means = [sum(p[k] for p in pixels)/len(pixels) for k in range(3)]
    return {'brilho': round(sum(lum)/len(lum), 2),
            'rgb_medio': [round(v, 2) for v in means],
            'luminancias': lum}


def sample_stats(path, duration):
    # Amostras internas: evita frames pretos de abertura/encerramento quando possível.
    times = [max(0.0, duration*f) for f in (0.2, 0.5, 0.8)] if duration > 0 else [0]
    frames = [sample_rgb(path, t) for t in times]
    avg_brightness = sum(f['brilho'] for f in frames)/len(frames)
    avg_rgb = [sum(f['rgb_medio'][k] for f in frames)/len(frames) for k in range(3)]
    motion = []
    for a,b in zip(frames, frames[1:]):
        motion.append(sum(abs(x-y) for x,y in zip(a['luminancias'], b['luminancias']))/len(a['luminancias']))
    return {'brilho_medio': round(avg_brightness, 2),
            'rgb_medio': [round(v, 2) for v in avg_rgb],
            'variacao_visual': round(sum(motion)/len(motion), 2) if motion else 0.0}


def technical_score(p):
    # Pontuação heurística: não representa avaliação estética.
    w,h = p['largura'],p['altura']
    resolution = min(1.0, min(w/1080, h/1080))
    return round(100*resolution)


def similarity(a,b):
    # Distância de brilho e cor entre amostras; 100 = médias muito semelhantes.
    brightness = abs(a['brilho_medio']-b['brilho_medio'])
    rgb = sum(abs(x-y) for x,y in zip(a['rgb_medio'], b['rgb_medio']))/3
    proportion = abs(math.log(max(a['proporcao'], 0.01)/max(b['proporcao'], 0.01)))
    motion = abs(a['variacao_visual']-b['variacao_visual'])
    return {
        'similaridade_brilho': round(max(0, 100-brightness/255*100), 1),
        'similaridade_cor': round(max(0, 100-rgb/255*100), 1),
        'similaridade_proporcao': round(max(0, 100-proportion*35), 1),
        'similaridade_variacao_visual': round(max(0, 100-motion/255*100), 1)
    }


def main():
    parser = argparse.ArgumentParser(description='Análise visual dos clipes de um vídeo TechMind Wealth')
    parser.add_argument('--video', required=True, help='Nome da pasta do projeto no canal')
    parser.add_argument('--perfil', default=PERFIL_PADRAO)
    parser.add_argument('--raiz', type=Path, help='Raiz do projeto; padrão: pasta acima de Automacao')
    parser.add_argument('--saida', type=Path, help='JSON de saída (padrão: pasta do projeto)')
    args = parser.parse_args()
    try:
        project = resolver_projeto(args.perfil, args.video, raiz=args.raiz)
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
    scenes = project / SCENES_DIR
    if not scenes.is_dir():
        parser.error(f'Pasta de cenas não encontrada: {scenes}')
    for name in ('ffmpeg', 'ffprobe'):
        if not shutil.which(name):
            parser.error(f'{name} não encontrado no PATH. Instale FFmpeg antes de executar.')

    result = {'video': args.video, 'gerado_em_utc': datetime.now(timezone.utc).isoformat(),
              'metodo': 'heuristicas tecnicas; nao avalia semantica, enquadramento ou licenca',
              'cenas': [], 'erros': []}
    total = 0
    for folder in sorted(p for p in scenes.iterdir() if p.is_dir()):
        clips = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ('.mp4', '.mov', '.mkv', '.webm'))
        scene = {'cena': folder.name, 'clipes': [], 'comparacoes_consecutivas': []}
        print(f'\n{folder.name}: {len(clips)} clipe(s)')
        for clip in clips:
            try:
                data = probe(clip)
                stats = sample_stats(clip, data['duracao_s'])
                item = {'arquivo': clip.name, **data, **stats, 'qualidade_tecnica_heuristica': technical_score(data)}
                scene['clipes'].append(item)
                total += 1
                print(f"  {clip.name}: {data['largura']}x{data['altura']}, {data['duracao_s']} s, brilho {stats['brilho_medio']}")
            except Exception as exc:
                result['erros'].append({'arquivo': str(clip), 'erro': str(exc)})
                print(f'  ERRO {clip.name}: {exc}', file=sys.stderr)
        for a,b in zip(scene['clipes'], scene['clipes'][1:]):
            values = similarity(a,b)
            scene['comparacoes_consecutivas'].append({'de': a['arquivo'], 'para': b['arquivo'], **values})
            print(f"  Compatibilidade {a['arquivo']} -> {b['arquivo']}: brilho {values['similaridade_brilho']}, cor {values['similaridade_cor']}, proporcao {values['similaridade_proporcao']}")
        result['cenas'].append(scene)
    out = args.saida or (project / 'relatorio_selecao_clipes.json')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'\nAnalisados: {total} | erros: {len(result["erros"])} | relatório: {out}')
    return 1 if result['erros'] else 0

if __name__ == '__main__':
    sys.exit(main())
