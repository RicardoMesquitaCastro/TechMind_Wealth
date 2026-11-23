#!/usr/bin/env python3
"""Busca assistida de clipes na API do Pexels para projetos TechMind Wealth.

Uso (PowerShell, dentro de Automacao):
  python .\baixador_clipes.py --video V003_Profissoes_IA
  python .\baixador_clipes.py --video V003_Profissoes_IA --cena 2

Nao modifica o motor nem substitui arquivos existentes.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent
VIDEOS = ROOT / '02_Videos'
API = 'https://api.pexels.com/videos/search'
QUERIES = {
    'Cena_01_Abertura': ['professional working laptop modern office', 'technology office people computers'],
    'Cena_02_Desenvolvimento': ['software developer programming computer', 'programmer typing code laptop'],
    'Cena_03_Analise_Dados': ['business analyst data dashboard', 'data analysis charts office'],
    'Cena_04_Marketing': ['digital marketing analytics laptop', 'marketing team strategy office'],
    'Cena_05_Encerramento': ['team collaboration office laptop', 'business people meeting technology'],
}


def load_env():
    env_path = Path(__file__).resolve().parent / '.env'
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding='utf-8-sig').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        if key.strip() == 'PEXELS_API_KEY' and not os.getenv('PEXELS_API_KEY'):
            os.environ['PEXELS_API_KEY'] = value.strip().strip('"\'')


def api_search(query, key, per_page=12):
    params = urllib.parse.urlencode({'query': query, 'per_page': per_page, 'orientation': 'portrait'})
    req = urllib.request.Request(API + '?' + params, headers={'Authorization': key, 'User-Agent': 'TechMindWealth/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.load(resp).get('videos', [])
    except urllib.error.HTTPError as exc:
        body = exc.read().decode('utf-8', 'replace')[:500]
        raise RuntimeError(f'Pexels HTTP {exc.code}: {body}') from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f'Falha de conexao com Pexels: {exc.reason}') from None


def pick_file(video):
    files = [f for f in video.get('video_files', []) if f.get('link') and f.get('file_type') == 'video/mp4']
    if not files:
        return None
    # Prioriza 1080p ou superior, evitando 4K desnecessario.
    files.sort(key=lambda f: (int(f.get('width') or 0) >= 1080, -abs(int(f.get('width') or 0) - 1080), int(f.get('height') or 0)), reverse=True)
    return files[0]


def candidates(query, key):
    results = []
    for video in api_search(query, key):
        media = pick_file(video)
        if not media:
            continue
        results.append({'id': video['id'], 'url': video.get('url', ''), 'duration': video.get('duration'),
                        'width': media.get('width'), 'height': media.get('height'), 'download': media['link'],
                        'creator': video.get('user', {}).get('name', '')})
    return results


def download_clip(item, destination):
    if destination.exists():
        raise FileExistsError(f'Arquivo ja existe: {destination}')
    temp = destination.with_suffix('.mp4.part')
    req = urllib.request.Request(item['download'], headers={'User-Agent': 'TechMindWealth/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=90) as response, temp.open('wb') as out:
            content_type = response.headers.get('Content-Type', '')
            if content_type and not ('video/' in content_type or 'octet-stream' in content_type):
                raise RuntimeError(f'Resposta nao parece video: {content_type}')
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        if temp.stat().st_size < 1024:
            raise RuntimeError('Download muito pequeno; possivel arquivo invalido')
        temp.replace(destination)
    finally:
        if temp.exists():
            temp.unlink()


def run(args):
    load_env()
    key = os.getenv('PEXELS_API_KEY', '').strip()
    if not key:
        raise RuntimeError('Inclua PEXELS_API_KEY=sua_chave em Automacao/.env (nao compartilhe a chave).')
    project = (VIDEOS / args.video).resolve()
    if project.parent != VIDEOS.resolve():
        raise ValueError('Nome de video invalido')
    manifest_path = project / 'manifest.json'
    if not manifest_path.exists():
        raise FileNotFoundError(f'Manifest nao encontrado: {manifest_path}')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
    scenes = manifest.get('cenas', [])
    if args.cena and not 1 <= args.cena <= len(scenes):
        raise ValueError(f'--cena deve estar entre 1 e {len(scenes)}')
    print(f'Projeto: {project.name} | cenas: {len(scenes)}')
    for number, scene in enumerate(scenes, 1):
        if args.cena and args.cena != number:
            continue
        folder_name = scene['pasta']
        if not re.fullmatch(r'[\w-]+', folder_name):
            raise ValueError(f'Nome de pasta invalido: {folder_name}')
        folder = project / '02_Cenas' / folder_name
        folder.mkdir(parents=True, exist_ok=True)
        names = scene.get('arquivos') or ([scene['arquivo']] if scene.get('arquivo') else [])
        if not names:
            print(f'Cena {number}: sem arquivos definidos no manifest; ignorando')
            continue
        print(f'\nCENA {number}: {folder_name}')
        metadata_path = folder / 'origem_clipes.json'
        metadata = json.loads(metadata_path.read_text(encoding='utf-8')) if metadata_path.exists() else {}
        for index, filename in enumerate(names):
            if Path(filename).name != filename or not filename.lower().endswith('.mp4'):
                raise ValueError(f'Nome de arquivo invalido: {filename}')
            destination = folder / filename
            if destination.exists():
                print(f'  {filename}: ja existe, preservado')
                continue
            terms = QUERIES.get(folder_name) or [folder_name.replace('_', ' ')]
            query = terms[index % len(terms)]
            print(f'\n  Buscar para {filename}: {query}')
            found = candidates(query, key)
            if not found:
                print('  Nenhum resultado. Confira manualmente no Pexels.')
                continue
            for i, item in enumerate(found[:8], 1):
                print(f"  [{i}] {item['duration']}s | {item['width']}x{item['height']} | {item['url']}")
            print('  [0] Pular este clipe')
            while True:
                choice = input('  Escolha o numero apos assistir no navegador: ').strip()
                if choice.isdigit() and 0 <= int(choice) <= min(8, len(found)):
                    break
                print('  Opcao invalida.')
            if choice == '0':
                continue
            chosen = found[int(choice) - 1]
            confirm = input(f"  Baixar {filename} de {chosen['url']}? [s/N]: ").strip().lower()
            if confirm not in ('s', 'sim'):
                print('  Download cancelado')
                continue
            print('  Baixando...')
            download_clip(chosen, destination)
            metadata[filename] = {'pexels_id': chosen['id'], 'source_url': chosen['url'],
                                  'creator': chosen['creator'], 'duration': chosen['duration'],
                                  'downloaded_at_utc': datetime.now(timezone.utc).isoformat(),
                                  'license_note': 'Verificar os termos do Pexels e restricoes de uso antes de publicar.'}
            metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(f'  Salvo: {destination}')
    print('\nConcluido. Revise os clipes visualmente antes de renderizar.')


def main():
    parser = argparse.ArgumentParser(description='Busca e download assistido de clipes do Pexels')
    parser.add_argument('--video', required=True, help='Nome da pasta do projeto em 02_Videos')
    parser.add_argument('--cena', type=int, help='Processar apenas uma cena (1 a N)')
    args = parser.parse_args()
    try:
        run(args)
    except (RuntimeError, ValueError, FileNotFoundError, urllib.error.URLError) as exc:
        print(f'ERRO: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
