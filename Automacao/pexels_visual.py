"""Pesquisa Pexels e galeria local PIV-001; não baixa originais."""
import argparse
import html
import json
import os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from pesquisador_visual import construir_pesquisas


def buscar(chave, consulta, limite):
    url = 'https://api.pexels.com/v1/search?' + urlencode(dict(query=consulta, orientation='portrait', per_page=limite))
    with urlopen(Request(url, headers={'Authorization': chave}), timeout=30) as resposta:
        return json.load(resposta)['photos']


def coletar(plano, chave, limite, busca=buscar):
    vistos = set()
    grupos = []
    res = plano['resolucao_preferencial']
    for pesquisa in plano['pesquisas']:
        consulta = pesquisa['consulta']
        fotos = busca(chave, consulta, limite)
        usada = consulta
        # Consultas extensas podem não retornar resultados; usar o elemento central.
        if not fotos:
            usada = consulta.split(' mood')[0]
            for trecho in (' somber', ' reverent', ' hopeful', ' uncertain', ' quiet', ' dramatic', ' peaceful', ' gentle', ' serene', ' open'):
                usada = usada.split(trecho)[0]
            fotos = busca(chave, usada, limite)
        grupo = dict(sentimento=pesquisa['sentimento'], consulta=consulta, consulta_api=usada, fotos=[])
        for f in fotos:
            if f['id'] in vistos or f['height'] <= f['width'] or f['width'] < res['largura'] or f['height'] < res['altura']:
                continue
            vistos.add(f['id'])
            grupo['fotos'].append(dict(id=f['id'], largura=f['width'], altura=f['height'], autor=f['photographer'], autor_url=f.get('photographer_url'), pagina=f['url'], miniatura=f['src']['medium'], original=f['src']['original'], licenca_url='https://www.pexels.com/license/', licenca='pendente de verificacao individual'))
        grupo['fotos'].sort(key=lambda f: abs(f['largura']/f['altura']-9/16))
        grupos.append(grupo)
    return grupos


def galeria(grupos):
    e = lambda s: html.escape(str(s), quote=True)
    partes = ['<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PIV-001 | Galeria</title><style>body{background:#101820;color:#eee;font:16px system-ui;margin:24px}section{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:16px}article{background:#202b36;padding:12px;border-radius:8px}img{width:100%;aspect-ratio:9/16;object-fit:cover}a{color:#a9d8ff}button{padding:12px}small{display:block}</style><h1>Despertar Pela Palavra — PIV-001</h1><p>Prévia recortada em 9:16. Abra a página original e confira a licença antes de aprovar.</p><button onclick="exportar()">Exportar seleção JSON</button>']
    for g in grupos:
        partes.append(f'<h2>{e(g["sentimento"])} — {e(g["consulta_api"])}</h2><section>')
        if not g['fotos']: partes.append('<p>Nenhuma fotografia nova atende aos filtros.</p>')
        for f in g['fotos']:
            dados = e(json.dumps(f, ensure_ascii=False))
            partes.append(f'<article><a href="{e(f["pagina"])}" target="_blank" rel="noopener"><img loading="lazy" src="{e(f["miniatura"])}" alt="Fotografia {e(f["id"])}"></a><p>{e(f["autor"])} · {f["largura"]} × {f["altura"]}</p><label><input type="checkbox" data-foto="{dados}"> Selecionar</label><small><a href="{e(f["licenca_url"])}" target="_blank" rel="noopener">Consultar licença</a></small></article>')
        partes.append('</section>')
    partes.append('''<script>function exportar(){const fotos=[...document.querySelectorAll('input:checked')].map(x=>JSON.parse(x.dataset.foto));const a=document.createElement('a');const u=URL.createObjectURL(new Blob([JSON.stringify(fotos,null,2)],{type:'application/json'}));a.href=u;a.download='selecao_visual.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}</script></html>''')
    return '\n'.join(partes)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--perfil', default='despertar_palavra')
    p.add_argument('--sentimentos', nargs='+', required=True)
    p.add_argument('--limite', type=int, default=12, choices=range(1,81), metavar='1-80')
    p.add_argument('--saida', type=Path, default=Path('Galeria_PIV001'))
    a = p.parse_args()
    chave = os.environ.get('PEXELS_API_KEY', '').strip()
    if not chave: p.exit(1, 'Defina PEXELS_API_KEY antes de executar.\n')
    try:
        perfil = json.loads((Path(__file__).resolve().parent/'perfis'/(a.perfil+'.json')).read_text(encoding='utf-8-sig'))
        grupos = coletar(construir_pesquisas(perfil, a.sentimentos), chave, a.limite)
        a.saida.mkdir(parents=True, exist_ok=True)
        (a.saida/'candidatas.json').write_text(json.dumps(grupos, ensure_ascii=False, indent=2), encoding='utf-8')
        destino = a.saida/'galeria.html'
        destino.write_text(galeria(grupos), encoding='utf-8')
        print(f'Fotografias candidatas: {sum(len(g["fotos"]) for g in grupos)}\nGaleria: {destino.resolve()}')
    except HTTPError as exc:
        p.exit(1, f'Erro HTTP Pexels: {exc.code}. Confira a chave ou limite de consultas.\n')
    except (URLError, OSError, ValueError, KeyError, TypeError) as exc:
        p.exit(1, f'Erro: {exc}\n')

if __name__ == '__main__':
    main()
