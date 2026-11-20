"""Lista vozes ElevenLabs e cria amostras MP3 sem renderizar videos."""
import argparse
import json
import os
from pathlib import Path
from motor_video import elevenlabs_request, synthesize_elevenlabs, load_local_env

HERE = Path(__file__).resolve().parent
TEXTO = ('Três tecnologias estão transformando o mercado de trabalho. '
         'E essa mudança já começou. A inteligência artificial está mudando nossa rotina.')

def main():
    parser = argparse.ArgumentParser(description='Teste de vozes ElevenLabs')
    parser.add_argument('--listar', action='store_true', help='Lista vozes disponiveis na conta')
    parser.add_argument('--ids', nargs='+', help='IDs de vozes para gerar amostras')
    parser.add_argument('--texto', default=TEXTO, help='Texto da amostra')
    args = parser.parse_args()
    if not args.listar and not args.ids:
        parser.error('Informe --listar ou --ids ID1 ID2')
    load_local_env()
    if not os.environ.get('ELEVENLABS_API_KEY'):
        raise SystemExit('Crie Automacao/.env com ELEVENLABS_API_KEY=sua_chave (sem aspas).')
    cfg = json.loads((HERE / 'config_global.json').read_text(encoding='utf-8-sig'))['audio']
    if args.listar:
        data = elevenlabs_request('voices')
        voices = data.get('voices', [])
        print(f'Vozes acessiveis: {len(voices)}')
        for v in voices:
            labels = v.get('labels') or {}
            print(f"{v.get('name','?')} | ID: {v.get('voice_id','?')} | "
                  f"idioma: {labels.get('language','nao informado')} | "
                  f"genero: {labels.get('gender','nao informado')} | "
                  f"sotaque: {labels.get('accent','nao informado')}")
        print('Obs.: vozes multilingues podem nao ter idioma especificado nos metadados.')
    if args.ids:
        out = HERE / 'amostras_vozes'
        out.mkdir(exist_ok=True)
        for idx, voice_id in enumerate(args.ids, 1):
            path = out / f'amostra_{idx:02}_{voice_id}.mp3'
            print(f'Gerando amostra {idx}/{len(args.ids)}: {voice_id}', flush=True)
            words = synthesize_elevenlabs(args.texto, voice_id, float(cfg.get('velocidade_narracao', 1.05)), path, cfg)
            print(f'OK: {path} ({len(words)} palavras alinhadas)', flush=True)
    print('Concluido.')

if __name__ == '__main__':
    main()
