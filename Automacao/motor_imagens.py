#!/usr/bin/env python3
"""Download de fotografias por manifest. Commons prioritario."""
import argparse, json, os, sys, time, hashlib, io, re, html, shutil, tempfile
import urllib.request, urllib.parse, urllib.error
from pathlib import Path
from datetime import datetime, timezone
from PIL import Image, ImageOps
ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / 'Automacao' / '_temporarios' / 'cache_imagens_v6'

BLOCKED=set()
LAST_REQUEST={}
REQUEST_HISTORY={}
ADAPTIVE={}
SUCCESS={}
def adjust(group,ok):
    if group != "wikimedia": return
    if not ok:
        SUCCESS[group]=0; ADAPTIVE[group]=CONFIG["intervalo_maximo"]
    else:
        SUCCESS[group]=SUCCESS.get(group,0)+1
        if SUCCESS[group]>=10:
            ADAPTIVE[group]=max(CONFIG["intervalo_minimo"],ADAPTIVE.get(group,5)-1); SUCCESS[group]=0
            print("  Intervalo adaptativo:",ADAPTIVE[group],"s")
STATS={"requisicoes":{},"erros":{},"cache":0}
def count(kind,key):
    STATS[kind][key]=STATS[kind].get(key,0)+1
def group_for(url):
    host=urllib.parse.urlsplit(url).hostname or ""
    return "wikimedia" if host.endswith(".wikimedia.org") else host
def suspend(group,delay):
    CACHE.mkdir(parents=True,exist_ok=True)
    (CACHE/("pause_"+hashlib.sha256(group.encode()).hexdigest()+".json")).write_text(str(time.time()+delay))
    BLOCKED.add(group)


def fetch_once(url, headers=None, limit=40*1024*1024):
    from email.utils import parsedate_to_datetime
    host=urllib.parse.urlsplit(url).hostname or ''
    if urllib.parse.urlsplit(url).scheme != 'https': raise ValueError('URL sem HTTPS')
    group='wikimedia' if host.endswith('.wikimedia.org') else host
    CACHE.mkdir(parents=True,exist_ok=True)
    pause=CACHE/('pause_'+hashlib.sha256(group.encode()).hexdigest()+'.json')
    if group in BLOCKED or (pause.exists() and float(pause.read_text())>time.time()):
        BLOCKED.add(group); raise RuntimeError('Fornecedor em pausa: '+group)
    time.sleep(max(0,ADAPTIVE.get(group,CONFIG['intervalos'].get(group,CONFIG['intervalo_requisicoes_seg']))-(time.monotonic()-LAST_REQUEST.get(group,0))))
    history=REQUEST_HISTORY.setdefault(group,[])
    ceiling=CONFIG.get('max_requisicoes_por_minuto',{}).get(group,0)
    if ceiling:
        while True:
            now=time.monotonic()
            history[:]=[t for t in history if now-t<60]
            if len(history)<ceiling: break
            time.sleep(max(0.01,60-(now-history[0])))
    LAST_REQUEST[group]=time.monotonic()
    if ceiling: history.append(LAST_REQUEST[group])
    count("requisicoes",group)
    try:
        req=urllib.request.Request(url,headers={'User-Agent':'TechMindWealth/17.0 (local image selection)',**(headers or {})})
        with urllib.request.urlopen(req,timeout=40) as r:
            data=r.read(limit+1)
            if len(data)>limit: raise ValueError('Resposta muito grande')
            adjust(group,True)
            return data
    except urllib.error.HTTPError as e:
        count("erros",group+":"+str(e.code))
        if e.code in (503,504): adjust(group,False)
        if e.code==429:
            delay=CONFIG['pausa_429_seg']; retry=e.headers.get('Retry-After','')
            try: delay=max(delay,int(retry) if retry.isdigit() else parsedate_to_datetime(retry).timestamp()-time.time())
            except (ValueError,TypeError,OverflowError): pass
            pause.write_text(str(time.time()+delay)); BLOCKED.add(group)
            print('  HTTP 429: fornecedor suspenso:',group)
        raise

def fetch(url, headers=None, limit=40*1024*1024):
    group=group_for(url)
    ov=group=='api.openverse.org'
    attempts=CONFIG['openverse_tentativas'] if ov else CONFIG['tentativas_504']
    for attempt in range(attempts):
        try: return fetch_once(url, headers, limit)
        except urllib.error.HTTPError as e:
            if e.code not in (503,504): raise
            if attempt+1>=attempts:
                if ov: suspend(group,CONFIG['openverse_pausa'])
                raise
            time.sleep((CONFIG['openverse_espera'] if ov else CONFIG['espera_504_seg'])*2**attempt)


def acquisition_urls(p,args):
    if p.get('provider') == 'commons':
        # Solicitar URL oficial de miniatura grande, nunca construir URL de arquivo.
        # Tamanho padronizado; altura e largura reais conferidas no download.
        params=dict(action='query',pageids=p['id'],prop='imageinfo',iiprop='url|size',iiurlwidth=CONFIG["commons_aquisicao"],format='json',formatversion=2)
        url='https://commons.wikimedia.org/w/api.php?'+urllib.parse.urlencode(params)
        path=CACHE/(hashlib.sha256(url.encode()).hexdigest()+".acquisition.json")
        if path.exists() and time.time()-path.stat().st_mtime<CONFIG["cache_horas"]*3600:
            data=json.loads(path.read_text()); STATS["cache"]+=1
        else:
            data=json.loads(fetch(url))
            if data.get("query",{}).get("pages"): path.write_text(json.dumps(data))
        for page in data.get('query',{}).get('pages',[]):
            for info in page.get('imageinfo',[]):
                if info.get('thumburl'): yield info['thumburl']
                elif info.get("url"): yield info["url"]
        return
    yield from dict.fromkeys(u for u in [p.get('url'), *p.get('alternate_urls',[])] if u)

def fits(w,h,args):
    return nivel(w,h) is not None

def orientation_rank(p):
    w,h=p.get('width') or 0,p.get('height') or 0
    if not w or not h: return (5,1)
    r=w/h
    tier=0 if abs(r-9/16)<=0.04 else 1 if r<=0.69 else 2 if r<0.95 else 3 if r<=1.05 else 4
    return (tier,abs(r-9/16))

def vertical(p):
    return orientation_rank(p)[0]<3

def preview(p):
    url=p.get('thumbnail')
    if not url: raise ValueError('Miniatura indisponivel')
    path=CACHE/(hashlib.sha256(url.encode()).hexdigest()+'.thumb')
    if not path.exists():
        raw=fetch(url,limit=5*1024*1024)
        with Image.open(io.BytesIO(raw)) as im: im.verify()
        path.write_bytes(raw)
    else: STATS['cache']+=1
    return path

def commons_search(query, continuation=None):
    params = dict(action='query', generator='search', gsrsearch=query + ' filetype:bitmap' + (' filew:>=720 fileh:>=1280' if CONFIG['commons_filtro_dimensoes'] else ''),
                  gsrnamespace=6, gsrlimit=50, prop='imageinfo',
                  iiprop='url|size|mime|extmetadata', iiurlwidth=CONFIG["commons_miniatura"], format='json', formatversion=2)
    print('  Expressao API:',params['gsrsearch'])
    params.update(continuation or {})
    url = 'https://commons.wikimedia.org/w/api.php?' + urllib.parse.urlencode(params)
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (hashlib.sha256(url.encode()).hexdigest()+'.json')
    if path.exists() and time.time()-path.stat().st_mtime < CONFIG["cache_horas"]*3600:
        STATS["cache"]+=1
        data = json.loads(path.read_text(encoding='utf-8'))
    else:
        data = json.loads(fetch(url))
        if 'error' in data: raise RuntimeError(str(data['error']))
        if data.get('query', {}).get('pages'): path.write_text(json.dumps(data), encoding='utf-8')
    pages = data.get('query', {}).get('pages', [])
    print('  Commons: resultados brutos:', len(pages))
    results = []
    for page in pages:
        for info in page.get('imageinfo', []):
            m = info.get('extmetadata', {})
            def val(k): return m.get(k, {}).get('value', '')
            license_url = val('LicenseUrl')
            match = re.fullmatch(r'https?://creativecommons\.org/(?:licenses/by/(1\.0|2\.0|2\.5|3\.0|4\.0)|publicdomain/zero/1\.0)(?:/deed(?:\.[a-zA-Z-]+)?)?/?', license_url)
            if not match or val('Restrictions').strip():
                print('    Descartado:', page.get('title'), '| licenca/restricoes:', license_url, val('Restrictions')); continue
            license = 'by' if match.group(1) else 'cc0'
            creator = html.unescape(re.sub(r'<[^>]*>', '', val('Artist'))).strip()
            if license == 'by' and not creator:
                print('    Descartado:', page.get('title'), '| autor ausente'); continue
            if info.get('mime') not in ('image/jpeg','image/png'):
                print('    Descartado:', page.get('title'), '| formato:', info.get('mime')); continue
            results.append(dict(id=str(page['pageid']), url=info.get('url'), thumbnail=info.get('thumburl'), source_url=info.get('descriptionurl'), creator=creator, creator_url=None, license=license, license_url=license_url, source='wikimedia', provider='commons', width=info.get('width'), height=info.get('height'), title=page.get('title'), license_metadata_at_source=True))
    return results, data.get('continue')

def search(query, provider, page=1):
    if provider == 'commons': return commons_search(query)[0]
    if provider=='openverse':
        url='https://api.openverse.org/v1/images/?'+urllib.parse.urlencode(dict(q=query,category='photograph',size='large',license='cc0,by',page_size=20,page=page))
        headers={}
    else:
        from baixador_clipes import load_env
        load_env(); key=os.getenv('PEXELS_API_KEY','').strip()
        if not key: raise ValueError('PEXELS_API_KEY ausente')
        headers={'Authorization':key}
        url='https://api.pexels.com/v1/search?'+urllib.parse.urlencode(dict(query=query,per_page=40,page=page,orientation='portrait'))
    CACHE.mkdir(parents=True,exist_ok=True)
    path=CACHE/(hashlib.sha256(url.encode()).hexdigest()+'.json')
    if path.exists() and time.time()-path.stat().st_mtime<CONFIG["cache_horas"]*3600:
        STATS['cache']+=1
        data=json.loads(path.read_text(encoding='utf-8'))
    else:
        data=json.loads(fetch(url,headers))
        if data.get('results') or data.get('photos'):
            path.write_text(json.dumps(data),encoding='utf-8')
    print('  Resultados brutos:', len(data.get('results', data.get('photos', []))), '| total:', data.get('result_count', data.get('total_results', '?')))
    if provider=='openverse':
        return [dict(id=str(p['id']),url=p.get('url'),thumbnail=p.get('thumbnail'),source_url=p.get('foreign_landing_url'),creator=p.get('creator'),creator_url=p.get('creator_url'),license=p.get('license'),license_url=p.get('license_url'),source=p.get('source'),width=p.get('width'),height=p.get('height'),title=p.get('title')) for p in data['results'] if p.get('license') in ('cc0','by') and p.get('foreign_landing_url') and p.get('license_url') and (p.get('license')=='cc0' or p.get('creator'))]
    return [dict(id=str(p['id']),url=p.get('src',{}).get('original'),thumbnail=p.get('src',{}).get('medium'),alternate_urls=[p.get('src',{}).get(k) for k in ('large2x','portrait','large')],source_url=p.get('url'),creator=p.get('photographer'),creator_url=p.get('photographer_url'),license='pexels',license_url='https://www.pexels.com/license/',source='pexels',width=p.get('width'),height=p.get('height')) for p in data['photos']]

def select(items,used,args):
    eligible=[]
    for p in items:
        w,h=p.get('width'),p.get('height')
        reason=None
        if not p.get('url') or not p.get('source_url'): reason='URL ausente'
        elif not w or not h: reason='dimensoes ausentes'
        elif not fits(w,h,args): reason=f'resolucao metadados insuficiente: {w}x{h}'
        elif (p.get('provider',args.provider),p['id']) in used or p['source_url'] in used: reason='ja utilizada'
        if reason:
            if p.get('provider')=='commons': print('    Descartado:',p.get('title'), '|',reason)
        else: eligible.append(p)
    return sorted(eligible,key=lambda p:(*orientation_rank(p),p['license']!='cc0'))

def download(p,dest,args,hashes):
    raw=fetch(p['url']); digest=hashlib.sha256(raw).hexdigest()
    if digest in hashes: raise ValueError('Imagem repetida')
    with Image.open(io.BytesIO(raw)) as im:
        im=ImageOps.exif_transpose(im); im.load(); w,h=im.size
        if not fits(w,h,args): raise ValueError(f'Resolucao real insuficiente: {w}x{h}')
        temp=dest.with_suffix('.part')
        try:
            im.convert('RGB').save(temp,format='JPEG',quality=94)
            with Image.open(temp) as check: check.verify()
            temp.replace(dest)
        finally: temp.unlink(missing_ok=True)
    return w,h,digest

def load_history():
    path=CACHE/'pesquisas_aprovadas.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}

def learn(meta):
    theme=meta.get('original_query'); query=meta.get('query')
    if not theme or not query: return
    history=load_history(); entries=history.setdefault(theme,{})
    entries[query]=entries.get(query,0)+1
    CACHE.mkdir(parents=True,exist_ok=True)
    (CACHE/'pesquisas_aprovadas.json').write_text(json.dumps(history,ensure_ascii=False,indent=2),encoding='utf-8')

def queries(scene):
    original = scene['pesquisa_imagem']
    alternatives = scene.get('pesquisas_alternativas', [])
    theme = CONFIG['temas'].get(original, {})
    history=load_history().get(original, {})
    learned=sorted(history,key=lambda q:-history[q])
    return list(dict.fromkeys(q.strip() for q in [*learned, *alternatives, *theme.get('alternativas', []), original] if q.strip()))


def candidates_for_scene(scene, args, used):
    seen=set()
    providers=CONFIG['fornecedores'] if args.provider=='auto' else [args.provider]
    if any(p not in CONFIG['fornecedores'] for p in providers): raise ValueError('Fornecedor desativado')
    for provider in providers:
        budget=0
        qs=queries(scene)
        if provider=="commons": qs=qs+['incategory:"'+x+'"' for x in scene.get("categorias_commons",CONFIG["temas"].get(scene["pesquisa_imagem"],{}).get("categorias_commons",[]))]
        pending=[(q,None) for q in qs]
        for page in range(1, (args.commons_pages if provider=='commons' else args.search_pages)+1):
            following=[]
            for query,continuation in pending:
                group='wikimedia' if provider=='commons' else 'api.openverse.org'
                cap=CONFIG['commons_max_pesquisas'] if provider=='commons' else CONFIG['openverse_max_pesquisas']
                if budget>=cap or group in BLOCKED: break
                budget+=1
                print('  Pesquisa:',query,'| fornecedor:',provider,'| pagina:',page)
                try:
                    if provider=='commons': items,next_page=commons_search(query,continuation)
                    else: items,next_page=search(query,provider,page),page+1
                except Exception as e:
                    print(f'  Falha na pesquisa: {type(e).__name__}: {e}'); continue
                for p in items: p['provider']=provider
                eligible=select(items,used,args)
                print(f'  Apos filtro de licenca/metadados: {len(items)} | elegiveis: {len(eligible)}')
                offered=0
                for p in eligible:
                    identity=(provider,p['id'])
                    if identity in seen: continue
                    if group in BLOCKED: break
                    seen.add(identity); offered+=1
                    yield p,query
                    if offered>=CONFIG['miniaturas_por_pagina']: break
                if next_page and next_page!=continuation: following.append((query,next_page))
            if budget>=cap or group in BLOCKED or not following: break
            pending=following


def original_ok(path):
    with Image.open(path) as im: return fits(*ImageOps.exif_transpose(im).size,None)

def nivel(w,h):
    # Sem ampliar o primeiro plano: horizontais usam largura do quadro.
    return next(((a,b) for a,b in CONFIG['resolucoes_video'] if w >= a and h >= b), None)

def padronizar(project, scenes, review=None):
    entries=[]
    for scene in scenes:
        dest=project/'02_Cenas'/scene['pasta']/scene['arquivo']
        original=dest.parent/'_original'/dest.name
        source=original if original.exists() else dest
        if not source.exists(): raise ValueError('Cena ausente: '+str(dest))
        with Image.open(source) as im: w,h=ImageOps.exif_transpose(im).size
        n=nivel(w,h)
        if n is None: raise ValueError('Resolucao insuficiente: '+str(source))
        entries.append((dest,original,source,n))
    size=min((n for _,_,_,n in entries),key=lambda n:n[0])
    approved_sizes=set()
    for i,(dest,_,_,_) in enumerate(entries,1):
        record=(review or {}).get(str(i),{})
        if record.get('status')=='aprovada' and hashlib.sha256(dest.read_bytes()).hexdigest()==record.get('arquivo_sha256'):
            with Image.open(dest) as im: approved_sizes.add(im.size)
    if approved_sizes:
        if len(approved_sizes)!=1: raise ValueError('Imagens aprovadas com resolucoes distintas')
        size=next(iter(approved_sizes))
        if any(n[0]<size[0] for _,_,_,n in entries): raise ValueError('Nova imagem abaixo da resolucao aprovada; reprove a candidata insuficiente')
    # Preparar tudo antes de substituir as imagens consumidas pelo motor de video.
    with tempfile.TemporaryDirectory(dir=project) as tmp:
        prepared=[]
        for i,(dest,original,source,n) in enumerate(entries):
            with Image.open(dest) as existing:
                if existing.size==size and original.exists():
                    path=Path(tmp)/f'{i}.jpg'; shutil.copy2(dest,path); prepared.append(path); continue
            with Image.open(source) as im:
                im=ImageOps.exif_transpose(im).convert('RGB')
                if not fits(*im.size,None): raise ValueError('Original nao vertical ou insuficiente')
                out=ImageOps.fit(im,size,method=Image.Resampling.LANCZOS)
                path=Path(tmp)/f'{i}.jpg'; out.save(path,quality=94)
            prepared.append(path)
        for dest,original,source,n in entries:
            if not original.exists():
                original.parent.mkdir(exist_ok=True); shutil.copy2(source,original)
        for (dest,original,source,n),path in zip(entries,prepared): path.replace(dest)
    (project/'resolucao_imagens.json').write_text(json.dumps({'resolucao':[ *size ],'exportacao':[1080,1920],'cenas':len(entries),'revisao_humana_necessaria':True},indent=2),encoding='utf-8')
    print('  Resolucao uniforme:',*size)

from plano_visual import plano
from configuracao import carregar_configuracao, resolver_diretorio_canal, resolver_projeto

PERFIS_POR_CANAL = {'03_Videos_Biblicos': 'despertar_palavra', '02_Videos': 'techmind_wealth'}

def run(args):
    from validador_visual import ValidadorVisual
    validator = None
    canal = getattr(args, 'canal', None)
    perfil = getattr(args, 'perfil', None) or PERFIS_POR_CANAL.get(canal, 'despertar_palavra')
    cfg = carregar_configuracao(perfil)
    base = resolver_diretorio_canal(perfil, cfg=cfg)
    if canal and base != (ROOT / canal).resolve():
        raise ValueError('--perfil e --canal apontam para canais diferentes')
    projects = [resolver_projeto(perfil, video, cfg=cfg) for video in args.video]
    used=set(); hashes=set(); failures=[]
    for meta in base.glob('*/02_Cenas/*/origem_imagens.json'):
        p=json.loads(meta.read_text(encoding='utf-8')); used.add((p.get('provider','pexels'),str(p.get('id',p.get('pexels_id'))))); used.add(p.get('source_url')); hashes.add(p.get('sha256'))
    for video, project in zip(args.video, projects):
        manifest=json.loads((project/'manifest.json').read_text(encoding='utf-8-sig'))
        settings={}
        if manifest.get('modo')=='musical':
            settings={**cfg.get('musical',{}), **manifest.get('musical',{})}
        scenes,groups=plano(manifest,settings)
        print('Plano visual:',len(scenes),'imagens; IDs originais preservados')
        review_path=project/'revisao_imagens.json'
        review=json.loads(review_path.read_text(encoding='utf-8')) if review_path.exists() else {}
        for status, numbers in [('aprovada',args.aprovar),('reprovada',args.reprovar)]:
            for n in numbers:
                if not 1<=n<=len(scenes): raise ValueError('Cena invalida')
                sc=scenes[n-1]; folder=project/'02_Cenas'/sc['pasta']; dest=folder/sc['arquivo']
                if not dest.exists():
                    if status=='reprovada' and review.get(str(n),{}).get('status')=='reprovada': continue
                    raise ValueError('Imagem ausente para revisao: '+str(n))
                meta=json.loads((folder/'origem_imagens.json').read_text(encoding='utf-8'))
                record=review.setdefault(str(n),{'rejeitadas':[]})
                digest=hashlib.sha256(dest.read_bytes()).hexdigest()
                if status=='aprovada' and (record.get('status'),record.get('arquivo_sha256'))!=(status,digest): learn(meta)
                record.update(status=status,arquivo_sha256=digest)
                if status=='reprovada': record['rejeitadas'].append(meta)
        review_path.write_text(json.dumps(review,ensure_ascii=False,indent=2),encoding='utf-8')
        for record in review.values():
            for p in record.get('rejeitadas',[]):
                used.update([(p.get('provider'),str(p.get('id'))),p.get('source_url')]); hashes.add(p.get('sha256'))
        if args.cena is not None and not 1<=args.cena<=len(scenes): raise ValueError('Cena invalida')
        for i,scene in enumerate(scenes,1):
            if args.cena is not None and i!=args.cena: continue
            folder=(project/'02_Cenas'/scene['pasta']).resolve(); dest=(folder/scene['arquivo']).resolve()
            if folder.parent!=(project/'02_Cenas').resolve() or dest.parent!=folder or dest.suffix.lower() not in ('.jpg','.jpeg'): raise ValueError('Caminho ou formato invalido')
            query=scene['pesquisa_imagem']; print(f'{video} cena {i}/{len(scenes)}: {query}')
            folder.mkdir(parents=True,exist_ok=True)
            essentials=scene.get('elementos_visuais_essenciais', CONFIG['temas'].get(query, {}).get('essenciais', []))
            meta_path=folder/'origem_imagens.json'
            original_path=folder/'_original'/dest.name
            try:
                record=review.get(str(i),{})
                same=dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest()==record.get('arquivo_sha256')
                if same and record.get('status')=='aprovada' and original_path.exists() and original_ok(original_path):
                    print('  Preservada por aprovacao humana'); continue
                if validator is None: validator=ValidadorVisual(CONFIG)
                rejected=same and record.get('status')=='reprovada'
                if dest.exists():
                    with Image.open(original_path if original_path.exists() else dest) as im:
                        im=ImageOps.exif_transpose(im)
                        result=validator.avaliar(im,query,essentials)
                        w,h=im.size
                    print('  Avaliacao existente:',json.dumps(result,ensure_ascii=False))
                    if not rejected and result['aprovada'] and original_path.exists() and fits(w,h,args):
                        print('  Preservada apos avaliacao visual'); continue
                    if args.somente_validar:
                        raise RuntimeError('Imagem existente reprovada')
                    backup=ROOT/'Automacao'/'_temporarios'/'imagens_reprovadas'/video/folder.name/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
                    backup.mkdir(parents=True,exist_ok=True)
                    shutil.move(str(dest),str(backup/dest.name))
                    if meta_path.exists(): shutil.move(str(meta_path),str(backup/meta_path.name))
                    if original_path.exists(): shutil.move(str(original_path),str(backup/('original_'+dest.name)))
                    print('  Original preservado em:',backup)
                if args.somente_validar: raise RuntimeError('Imagem ausente')
                with tempfile.TemporaryDirectory(dir=folder) as tempdir:
                    accepted=[]; ranked=[]; approved_count=0; acquisition_failures=0
                    queue_path=CACHE/('approved_'+hashlib.sha256(json.dumps([video,i,query,essentials],sort_keys=True).encode()).hexdigest()+'.json')
                    CACHE.mkdir(parents=True,exist_ok=True)
                    previous=json.loads(queue_path.read_text()) if queue_path.exists() else []
                    attempted=set()
                    def acquire(batch):
                        nonlocal acquisition_failures
                        for _,p,actual_query in sorted(batch,key=lambda x:(*orientation_rank(x[1]),-x[0])):
                            identity=(p['provider'],p['id'])
                            if p["provider"] not in CONFIG["fornecedores"] or identity in attempted or identity in used or p['source_url'] in used: continue
                            attempted.add(identity)
                            candidate=Path(tempdir)/('candidate_'+str(len(accepted))+'.jpg')
                            try:
                                for url in acquisition_urls(p,args):
                                    try:
                                        w,h,digest=download({**p,'url':url},candidate,args,hashes)
                                        with Image.open(candidate) as im: result=validator.avaliar(im,query,essentials)
                                        if not result['aprovada']: raise ValueError('Arquivo final reprovado pelo CLIP')
                                        meta={**p,'acquisition_url':url,'width':w,'height':h,'sha256':digest,'query':actual_query,'original_query':query,'downloaded_at_utc':datetime.now(timezone.utc).isoformat(),'license_verified_at_source':False,'license_note':'Verificar licenca na fonte, atribuir autor e indicar adaptacoes.','validacao_visual':result}
                                        with Image.open(candidate) as im:
                                            cropped=ImageOps.fit(im,nivel(*im.size),method=Image.Resampling.LANCZOS)
                                            final_result=validator.avaliar(cropped,query,essentials)
                                        if not final_result['aprovada']: raise ValueError('Recorte final reprovado pelo CLIP')
                                        meta['validacao_recorte']=final_result
                                        accepted.append((result['similaridade'],candidate,meta)); return
                                    except urllib.error.HTTPError as e:
                                        if e.code==429: raise
                                        print('  Arquivo descartado:',e)
                                    except Exception as e: print('  Arquivo descartado:',e)
                                acquisition_failures+=1
                            except Exception as e:
                                acquisition_failures+=1; print('  Aquisicao indisponivel:',e)
                    if previous:
                        previous=[entry for entry in previous if entry[1].get("provider") in CONFIG["fornecedores"] and select([entry[1]],used,args)]
                        print('  Retomando candidatos aprovados:',len(previous)); approved_count+=len(previous); acquire(previous)
                    if not accepted:
                        for n,(p,actual_query) in enumerate(candidates_for_scene(scene,args,used)):
                            if n>=CONFIG['max_miniaturas_por_cena']: break
                            if (p['provider'],p['id']) in attempted: continue
                            try:
                                thumb=preview(p)
                                # Preservar cache V6: apenas parametros antigos participam da chave.
                                score_config={k:CONFIG[k] for k in ('modelo','similaridade_minima','similaridade_essencial','margem_negativa','negativos')}
                                score_config['enquadramento']='9:16-v17'
                                key=hashlib.sha256(thumb.read_bytes()+json.dumps([query,essentials,score_config],sort_keys=True).encode()).hexdigest()
                                scorepath=CACHE/(key+'.score.json')
                                if scorepath.exists(): result=json.loads(scorepath.read_text())
                                else:
                                    with Image.open(thumb) as im:
                                        cropped=ImageOps.fit(ImageOps.exif_transpose(im).convert('RGB'),(225,400),method=Image.Resampling.LANCZOS)
                                        result=validator.avaliar(cropped,query,essentials)
                                    scorepath.write_text(json.dumps(result))
                                print('  CLIP miniatura:',p.get('title'),json.dumps(result,ensure_ascii=False))
                                if result['aprovada']:
                                    entry=(result['similaridade'],p,actual_query); ranked.append(entry); approved_count+=1
                                    previous.append(entry); queue_path.write_text(json.dumps(previous),encoding='utf-8')
                            except Exception as e: print('  Miniatura descartada:',e)
                            if len(ranked)>=CONFIG['candidatos_para_ranking']:
                                acquire(ranked); ranked=[]
                                if accepted: break
                        if ranked: acquire(ranked)
                    if not accepted:
                        raise RuntimeError(f'{approved_count} candidato(s) aprovado(s) em miniatura; nenhum arquivo final obtido ({acquisition_failures} falhas de aquisicao/validacao final)' if approved_count else 'Nenhum candidato aprovado em miniatura; verificar disponibilidade dos fornecedores e resultados CLIP')
                    _,candidate,meta=max(accepted,key=lambda item:(nivel(item[2]['width'],item[2]['height'])[0],-orientation_rank(item[2])[0],item[0]))
                    original_path.parent.mkdir(exist_ok=True)
                    candidate.replace(original_path)
                    with Image.open(original_path) as im:
                        ImageOps.fit(im,nivel(*im.size),method=Image.Resampling.LANCZOS).save(dest,quality=94)
                    try: meta_path.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
                    except Exception: dest.unlink(missing_ok=True); raise
                    used.update([(meta['provider'],meta['id']),meta['source_url']]); hashes.add(meta['sha256'])
                    print('  Salvo:',dest.name,meta['width'],meta['height'],meta['validacao_visual']['similaridade'])
            except Exception as e: failures.append(f'{video} cena {i}: {e}'); print('  ERRO:',e)
        if not args.somente_validar and args.cena is None and not any(f.startswith(video+' cena ') for f in failures):
            try:
                all_approved=all(review.get(str(n),{}).get('status')=='aprovada' and hashlib.sha256((project/'02_Cenas'/sc['pasta']/sc['arquivo']).read_bytes()).hexdigest()==review[str(n)].get('arquivo_sha256') for n,sc in enumerate(scenes,1))
                sizes=set()
                if all_approved:
                    for sc in scenes:
                        with Image.open(project/'02_Cenas'/sc['pasta']/sc['arquivo']) as im: sizes.add(im.size)
                if all_approved and len(sizes)==1 and list(next(iter(sizes))) in CONFIG['resolucoes_video']:
                    print('  Resolucao aprovada preservada:',*next(iter(sizes)))
                else: padronizar(project, scenes, review)
                for n,sc in enumerate(scenes,1):
                    if review.get(str(n),{}).get('status')=='aprovada':
                        dest=project/'02_Cenas'/sc['pasta']/sc['arquivo']
                        review[str(n)]['arquivo_sha256']=hashlib.sha256(dest.read_bytes()).hexdigest()
                review_path.write_text(json.dumps(review,ensure_ascii=False,indent=2),encoding='utf-8')
            except Exception as e: failures.append(f'{video}: {e}'); print('  Padronizacao pendente:',e)
    print('Estatisticas:',json.dumps(STATS,ensure_ascii=False))
    print('Revise imagens, licencas na fonte e creditos antes de publicar.')
    if failures: raise RuntimeError(f'{len(failures)} cena(s) pendente(s)')

CONFIG = json.loads(Path(__file__).with_name("config_imagens.json").read_text(encoding="utf-8"))

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--video',nargs='+',required=True); parser.add_argument('--canal',choices=PERFIS_POR_CANAL); parser.add_argument('--provider',choices=['auto','openverse','commons'],default='auto'); parser.add_argument('--cena',type=int); parser.add_argument('--min-width',type=int,default=1080); parser.add_argument('--min-height',type=int,default=1920)
    parser.add_argument('--perfil', help='Perfil do canal (padrão: despertar_palavra)')
    parser.add_argument('--commons-pages',type=int,choices=range(1,11),default=2)
    parser.add_argument('--search-pages',type=int,choices=range(1,11),default=3)
    parser.add_argument('--somente-validar',action='store_true')
    parser.add_argument('--aprovar',nargs='+',type=int,default=[])
    parser.add_argument('--reprovar',nargs='+',type=int,default=[])
    try: run(parser.parse_args())
    except Exception as e: print(f'ERRO: {e}',file=sys.stderr); sys.exit(1)
if __name__=='__main__': main()
