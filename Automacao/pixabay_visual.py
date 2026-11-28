"""PIV-001: uma pesquisa manual por execucao, com cache de 24 horas."""
import argparse, hashlib, json, os, re, time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from pexels_visual import galeria
from configuracao import carregar_configuracao
from persistencia_visual import bloqueio, gravar_json, ler_json
from rede_visual import RedeVisual, politica_coleta


def buscar(chave, consulta, limite, cache, abrir=urlopen, *, rede=None):
    params = dict(q=consulta, image_type='photo', orientation='vertical', safesearch='true', per_page=limite)
    ident = hashlib.sha256(json.dumps([hashlib.sha256(chave.encode()).hexdigest(),params],sort_keys=True).encode()).hexdigest()
    cache.mkdir(parents=True, exist_ok=True)
    arquivo = cache / (ident + '.json')
    ttl = rede.regra["cache_pesquisa_segundos"] if rede is not None else 86400
    agora = rede.agora if rede is not None else time.time

    def atual():
        return arquivo.exists() and agora() - arquivo.stat().st_mtime < ttl

    if atual():
        print('Cache: nenhuma consulta API realizada.')
        return ler_json(arquivo, {})

    with bloqueio(cache / (ident + '.lock')):
        if atual():
            print('Cache: nenhuma consulta API realizada.')
            return ler_json(arquivo, {})

        def consultar():
            req = Request('https://pixabay.com/api/?' + urlencode(dict(key=chave, **params)),
                          headers={'User-Agent': 'TechMind-Wealth/1.0 (Python; Pixabay API client)',
                                   'Accept': 'application/json'})
            with abrir(req, timeout=30) as resposta:
                return json.load(resposta)

        dados = rede.executar('pesquisa', consultar) if rede is not None else consultar()
        gravar_json(arquivo, dados)
        print('API: uma consulta realizada.')
        return dados



def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--perfil',default='despertar_palavra'); p.add_argument('--limite',type=int,default=12,choices=range(3,201),metavar='3-200')
    p.add_argument('--saida',type=Path,default=Path('Galeria_PIV001_Pixabay'))
    a=p.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9_-]+',a.perfil): p.error('Perfil invalido')
    chave=os.environ.get('PIXABAY_API_KEY','').strip()
    if not chave: p.error('Defina PIXABAY_API_KEY')
    try:
        cfg=json.loads((Path(__file__).resolve().parent/'perfis'/(a.perfil+'.json')).read_text(encoding='utf-8-sig'))['identidade_visual']
        sentimentos=cfg['catalogo_emocional']
        print('Sentimentos:', ', '.join(sentimentos))
        sentimento=input('Sentimento: ').strip().lower()
        if sentimento not in sentimentos: p.error('Sentimento invalido')
        print('Sugestoes locais:', ', '.join(sentimentos[sentimento]))
        consulta=' '.join(input('Digite sua pesquisa em ingles: ').split())
        if not 1<=len(consulta)<=100: p.error('Consulta deve ter 1 a 100 caracteres')
        if input(f'Pesquisar "{consulta}" no Pixabay? [s/N]: ').strip().lower()!='s': return
        raiz = Path(__file__).resolve().parent.parent
        banco = raiz / 'Banco_Visual'
        regra = politica_coleta(carregar_configuracao(a.perfil), 'pixabay')
        rede = RedeVisual(banco / '.rede_visual', 'pixabay', regra)
        dados = buscar(chave, consulta, a.limite, banco / '.cache_pixabay_pesquisa', rede=rede)
        fotos=[]; vistos=set()
        for f in dados['hits']:
            w,h=f['imageWidth'],f['imageHeight']
            if f['id'] in vistos or w<1080 or h<1920 or h<=w: continue
            vistos.add(f['id'])
            fotos.append(dict(id=f['id'],provedor='pixabay',largura=w,altura=h,autor=f['user'],pagina=f['pageURL'],miniatura=f['webformatURL'],original=f.get('imageURL'),licenca_url='https://pixabay.com/service/license-summary/',licenca='pendente de verificacao individual',sentimento=sentimento))
        fotos.sort(key=lambda f:abs(f['largura']/f['altura']-9/16))
        grupos=[dict(sentimento=sentimento,consulta=consulta,consulta_api=consulta,fotos=fotos)]
        a.saida.mkdir(parents=True,exist_ok=True)
        (a.saida/'candidatas.json').write_text(json.dumps(grupos,ensure_ascii=False,indent=2),encoding='utf-8')
        pagina=galeria(grupos).replace('<h1>','<p>Fonte das fotografias: <a href="https://pixabay.com/" target="_blank" rel="noopener">Pixabay</a>. Download manual na pagina de cada foto.</p><h1>',1)
        (a.saida/'galeria.html').write_text(pagina,encoding='utf-8')
        print('Fotografias:',len(fotos),'| Galeria:',a.saida/'galeria.html')
    except RuntimeError as e: p.exit(1, str(e).replace(chave, '[credencial omitida]') + '\n')
    except HTTPError as e: p.exit(1,f'Erro HTTP Pixabay: {e.code}\n')
    except (OSError,ValueError,KeyError,TypeError,URLError,EOFError): p.exit(1,'Falha na pesquisa ou configuracao.\n')

if __name__=='__main__': main()
