"""Amostras A/B da voz ElevenLabs sem renderizar vídeo ou modificar manifest.

Usa a mesma chave .env e o mesmo modelo do motor_video.py.
Cada amostra possui alinhamento de palavras para futuras conferências.
"""
import argparse
import base64
import json
import re
from pathlib import Path
from motor_video import elevenlabs_request, elevenlabs_words

HERE = Path(__file__).resolve().parent


def nome_seguro(valor):
    return re.sub(r'[^a-zA-Z0-9_-]', '_', valor)


def main():
    parser = argparse.ArgumentParser(description='Compara naturalidade da voz Brian com testes A/B')
    parser.add_argument('--apenas-original', action='store_true', help='Testa apenas o texto original')
    parser.add_argument('--stability', type=float, nargs='+', help='Substitui valores de stability para o teste')
    parser.add_argument('--texto', help='Texto especifico a testar, sem alterar o roteiro')
    args = parser.parse_args()
    cfg = json.loads((HERE / 'config_global.json').read_text(encoding='utf-8-sig'))['audio']
    eleven = cfg['elevenlabs']
    test = cfg.get('testes_narracao', {})
    stabilities = args.stability or test.get('stability_opcoes', [0.35, 0.50, 0.65])
    if any(not 0 <= x <= 1 for x in stabilities):
        parser.error('stability deve estar entre 0 e 1')
    if args.texto:
        phrases = {'personalizado': args.texto}
    else:
        phrases = test.get('frases') or {'original': 'E essa mudança já começou.'}
        if args.apenas_original:
            phrases = {'original': phrases['original']}
    out = HERE / 'amostras_prosodia'
    out.mkdir(exist_ok=True)
    entries = []
    total = len(phrases) * len(stabilities)
    print(f'Preparando {total} amostras. Cada uma consome creditos ElevenLabs.', flush=True)
    for label, phrase in phrases.items():
        for stability in stabilities:
            settings = dict(eleven.get('voice_settings', {}))
            settings['stability'] = stability
            settings['speed'] = float(cfg.get('velocidade_narracao', 1.15))
            response = elevenlabs_request(
                f"text-to-speech/{eleven['voz_id']}/with-timestamps",
                {'text': phrase, 'model_id': eleven.get('modelo', 'eleven_multilingual_v2'),
                 'voice_settings': settings, 'output_format': 'mp3_44100_128'}
            )
            audio = response.get('audio_base64')
            alignment = response.get('alignment') or response.get('normalized_alignment')
            if not audio or not alignment:
                raise RuntimeError('API nao retornou audio e alinhamento completo')
            name = f'{nome_seguro(label)}_stability_{str(stability).replace(".", "_")}'
            audio_path = out / (name + '.mp3')
            audio_path.write_bytes(base64.b64decode(audio, validate=True))
            words = elevenlabs_words(phrase, alignment)
            entries.append({'nome': name, 'texto': phrase, 'stability': stability,
                            'speed': settings['speed'], 'arquivo': audio_path.name,
                            'palavras': words})
            print(f'OK: {audio_path.name}', flush=True)
    (out / 'comparacao.json').write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Concluido. Escute as amostras e escolha a melhor antes de renderizar o video.', flush=True)


if __name__ == '__main__':
    main()
