"""Teste Pixabay: pesquisa e download limitado, sem liberar imagens para produção."""
import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from PIL import Image, ImageOps
from pixabay_visual import buscar
from plano_visual import plano


def preparar_imagem(im, mw, mh, min_w=800, min_h=1280):
    """Amplia proporcionalmente, sem recortar nem deformar."""
    w, h = im.size
    if h <= w or w < min(min_w, mw) or h < min(min_h, mh):
        raise ValueError(f'Resolução recebida insuficiente: {w}x{h}')
    escala = max(1.0, mw / w, mh / h)
    if escala > 1:
        im = im.resize((math.ceil(w * escala), math.ceil(h * escala)),
                       Image.Resampling.LANCZOS)
    return im, escala


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--perfil', required=True)
    p.add_argument('--video', required=True)
    p.add_argument('--limite-downloads', type=int, default=3, choices=range(1, 20))
    p.add_argument('--min-largura', type=int, default=800)
    p.add_argument('--min-altura', type=int, default=1280)
    a = p.parse_args()
    if a.min_largura <= 0 or a.min_altura <= 0:
        p.error('Resolução alternativa deve ser positiva')
    if any(not x or not all(c.isalnum() or c in '_-' for c in x) for x in (a.perfil, a.video)):
        p.error('Perfil ou vídeo inválido')
    chave = os.getenv('PIXABAY_API_KEY', '').strip()
    if not chave:
        p.error('PIXABAY_API_KEY ausente')
    root = Path(__file__).resolve().parent.parent
    cfg = json.loads((root/'Automacao'/'perfis'/f'{a.perfil}.json').read_text(encoding='utf-8-sig'))
    video = root/cfg['canal']['diretorio']/a.video
    manifest = json.loads((video/'manifest.json').read_text(encoding='utf-8-sig'))
    items, groups = plano(manifest, cfg.get('musical', {}))
    out = root/'Banco_Visual'/a.perfil/'teste_automatico'/a.video
    out.mkdir(parents=True, exist_ok=True)
    report = out/'relatorio.json'
    records = json.loads(report.read_text(encoding='utf-8')) if report.exists() else []
    used = {r['id'] for r in records}
    hashes = {r['sha256'] for r in records}
    done = {r['pasta'] for r in records if (out/r['arquivo']).is_file()}
    resolution = cfg['identidade_visual']['resolucao_preferencial']
    mw, mh = resolution['largura'], resolution['altura']
    attempts = 0
    results = {}
    for group in groups:
        for idx in group:
            s = items[idx]; folder = s['pasta']; query = s.get('pesquisa_imagem')
            if not query or folder in done: continue
            if attempts >= a.limite_downloads: break
            if query not in results:
                try:
                    results[query] = buscar(chave, query, 20, root/'Banco_Visual'/'.cache_pixabay_pesquisa')['hits']
                except HTTPError as e:
                    p.exit(1, f'Erro HTTP pesquisa: {e.code}\n')
                except (OSError, ValueError, KeyError):
                    p.exit(1, 'Falha na consulta Pixabay.\n')
            candidates = [f for f in results[query] if f['imageWidth'] >= mw and f['imageHeight'] >= mh and f['imageHeight'] > f['imageWidth']]
            candidates.sort(key=lambda f: (abs(f['imageWidth']/f['imageHeight']-9/16), -f.get('likes',0)))
            for f in candidates:
                if f['id'] in used: continue
                url = f.get('imageURL') or f.get('largeImageURL')
                if not url: continue
                parsed = urlparse(url)
                host = parsed.hostname or ''
                if parsed.scheme != 'https' or not (host == 'pixabay.com' or host.endswith('.pixabay.com')): continue
                if attempts >= a.limite_downloads: break
                attempts += 1; used.add(f['id'])
                print(f'[{attempts}/{a.limite_downloads}] {folder}: Pixabay {f["id"]}', flush=True)
                try:
                    with urlopen(Request(url, headers={'User-Agent':'TechMind-Wealth/1.0'}), timeout=30) as response:
                        data = response.read(30*1024*1024+1)
                    if len(data)>30*1024*1024: continue
                    digest = hashlib.sha256(data).hexdigest()
                    if digest in hashes: continue
                    with Image.open(io.BytesIO(data)) as im:
                        im.load(); im = ImageOps.exif_transpose(im).convert('RGB'); w,h = im.size
                        try:
                            im, escala = preparar_imagem(im, mw, mh, a.min_largura, a.min_altura)
                        except ValueError as e:
                            print(e); continue
                        sw, sh = im.size
                        print(f'Resolução: {w}x{h} -> {sw}x{sh} | ampliação: {escala:.2f}x')
                        dest = out/folder/f'pixabay_{f["id"]}.jpg'
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with dest.open('xb') as stream: im.save(stream, format='JPEG', quality=95)
                    records.append(dict(id=f['id'], pasta=folder, consulta=query, arquivo=dest.relative_to(out).as_posix(), largura=sw, altura=sh, largura_recebida=w, altura_recebida=h, ampliada=escala>1, fator_ampliacao=escala, autor=f.get('user'), pagina=f.get('pageURL'), sha256=digest, licenca_url='https://pixabay.com/service/license-summary/', status='pendente_revisao_visual_e_licenca', liberado_producao=False))
                    hashes.add(digest); done.add(folder)
                    tmp=report.with_suffix('.tmp'); tmp.write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(report)
                    print('Salva para revisão:', dest); break
                except HTTPError as e:
                    print(f'HTTP download: {e.code}')
                    if e.code in (401,403,429): p.exit(1,'Download interrompido; verificar acesso API.\n')
                except (OSError, ValueError): print('Imagem não importada.')
            else:
                print('Sem candidata adequada:', folder)
        if attempts >= a.limite_downloads: break
    print(f'Tentativas nesta execução: {attempts}; imagens válidas acumuladas: {len(done)}/{len(items)}')
    print('Pasta de teste:', out)

if __name__ == '__main__':
    main()
