import argparse, json, pathlib, time, urllib.request, urllib.parse, urllib.error, hashlib, subprocess, shutil, re, html
from configuracao import resolver_projeto
BASE = pathlib.Path(__file__).resolve().parent
LIB = BASE / 'biblioteca_musical'
CFG = json.loads((BASE / 'config_trilhas.json').read_text(encoding='utf-8'))
CAT = LIB / 'catalogo.json'
LAST = 0

def save(path, data):
    tmp = path.with_suffix('.tmp'); tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8'); tmp.replace(path)

def request(url, limit):
    global LAST
    pause = LIB / '_cache' / 'pause.json'
    if pause.exists() and json.loads(pause.read_text())['until'] > time.time():
        raise RuntimeError('Fornecedor em pausa; tente mais tarde.')
    time.sleep(max(0, CFG['intervalo_segundos'] - (time.monotonic()-LAST)))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': CFG['user_agent']}), timeout=45) as r:
            data = r.read(limit+1)
            if len(data)>limit: raise RuntimeError('Arquivo excede limite.')
            return data
    except urllib.error.HTTPError as e:
        if e.code in (429,503,504):
            delay = e.headers.get('Retry-After',''); save(pause, {'until':time.time()+max(3600 if e.code==429 else 60, int(delay) if delay.isdigit() else 0)})
        raise
    finally: LAST=time.monotonic()

def search(q):
    params={'action':'query','generator':'search','gsrsearch':q+' filetype:audio','gsrnamespace':6,'gsrlimit':20,'prop':'imageinfo','iiprop':'url|size|mime|extmetadata','format':'json','formatversion':2}
    url='https://commons.wikimedia.org/w/api.php?'+urllib.parse.urlencode(params)
    p=LIB/'_cache'/(hashlib.sha256(url.encode()).hexdigest()+'.json')
    if p.exists() and time.time()-p.stat().st_mtime<CFG['cache_dias']*86400: return json.loads(p.read_text(encoding='utf-8'))
    data=json.loads(request(url, 5000000)); save(p,data); return data

def clean(s): return html.unescape(re.sub('<[^>]+>',' ',s or '')).strip()
def duration(p):
    return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',str(p)],text=True).strip())
def convert(src,dst,seconds=None):
    cmd=['ffmpeg','-v','error','-nostdin','-y','-i',str(src),'-vn']
    if seconds:
        cmd+=['-t',str(seconds),'-af',f"loudnorm=I={CFG['lufs']}:TP=-1.5:LRA=11,afade=t=in:d={CFG['fade_in']},afade=t=out:st={max(0,seconds-CFG['fade_out'])}:d={CFG['fade_out']}"]
    cmd+=['-ar','44100','-c:a','libmp3lame','-b:a','192k',str(dst)]
    subprocess.run(cmd,check=True)

def localizar_projeto(video, perfil=None):
    if perfil is not None:
        project = resolver_projeto(perfil, video)
        if not (project / 'manifest.json').is_file():
            raise FileNotFoundError(f'Manifest nao encontrado: {project}')
        return project

    projects = []
    for candidate in ('despertar_palavra', 'techmind_wealth'):
        try:
            project = resolver_projeto(candidate, video)
        except FileNotFoundError:
            continue
        if (project / 'manifest.json').is_file() and project not in projects:
            projects.append(project)
    if len(projects) != 1:
        raise ValueError('Projeto ausente ou ambiguo.')
    return projects[0]


def main():
    a=argparse.ArgumentParser(); a.add_argument('--video',required=True); a.add_argument('--categoria',default='introspeccao',choices=CFG['categorias']); a.add_argument('--duracao',type=float,default=CFG['duracao_padrao']); a.add_argument('--aprovar'); a.add_argument('--reprovar'); a.add_argument('--listar',action='store_true'); a.add_argument('--substituir',action='store_true'); a.add_argument('--perfil'); args=a.parse_args()
    if args.duracao<=0: a.error('Duracao invalida.')
    try:
        project = localizar_projeto(args.video, args.perfil)
    except (ValueError, FileNotFoundError) as exc:
        a.error(str(exc))
    for d in [*CFG['categorias'],'_pendentes','_reprovadas','_cache']: (LIB/d).mkdir(parents=True,exist_ok=True)
    if not CAT.exists(): save(CAT,{})
    catalog=json.loads(CAT.read_text(encoding='utf-8'))
    audio=project/'03_Audio'; audio.mkdir(exist_ok=True); dest=audio/'trilha_sonora.mp3'
    if args.listar:
        for k,v in catalog.items(): print(k,v['status'],v['titulo'],v['fonte'],v['arquivo'])
        return
    if args.aprovar or args.reprovar:
        k=args.aprovar or args.reprovar; v=catalog[k]
        if v['status']!='pendente': raise RuntimeError('Somente candidatas pendentes podem ser avaliadas.')
        if args.aprovar:
            print('Confira direitos da composicao e gravacao, ausencia de voz e licenca:',v['fonte'],v['licenca'])
            if input('Digite APROVAR para confirmar: ')!='APROVAR': return
        target=LIB/(v['categoria'] if args.aprovar else '_reprovadas')/(k+'.mp3'); shutil.move(str(LIB/v['arquivo']),target); v.update(status='aprovada' if args.aprovar else 'reprovada',arquivo=target.relative_to(LIB).as_posix()); save(CAT,catalog)
        if args.reprovar: return
    if dest.exists() and not args.substituir: print('Trilha existente preservada:',dest); return
    approved=[(k,v) for k,v in catalog.items() if v['status']=='aprovada' and v['categoria']==args.categoria and (LIB/v['arquivo']).is_file() and v['duracao']>=args.duracao]
    if args.aprovar: approved=[(args.aprovar,catalog[args.aprovar])] if catalog[args.aprovar]['duracao']>=args.duracao else []
    if approved:
        k,v=min(approved,key=lambda x:x[1].get('usos',0)); tmp=audio/'trilha_temporaria.mp3'; convert(LIB/v['arquivo'],tmp,args.duracao); tmp.replace(dest); save(audio/'creditos_trilha.json',v); v['usos']=v.get('usos',0)+1; save(CAT,catalog); print('Trilha preparada:',dest); return
    pending=[(k,v) for k,v in catalog.items() if v['status']=='pendente' and v['categoria']==args.categoria and v['duracao']>=args.duracao]
    if not pending:
        for q in CFG['categorias'][args.categoria][:CFG['max_consultas']]:
            print('Pesquisa:',q,flush=True)
            for page in search(q).get('query',{}).get('pages',[]):
                if len(pending)>=CFG['max_candidatas']: break
                info=page.get('imageinfo',[{}])[0]; meta=info.get('extmetadata',{}); get=lambda key:clean(meta.get(key,{}).get('value',''))
                license=get('LicenseShortName'); k=str(page['pageid'])
                if k in catalog or not re.fullmatch(r'CC BY (1\.0|2\.0|2\.5|3\.0|4\.0)|CC0( 1\.0)?',license,re.I): continue
                if not info.get('mime','').startswith('audio/') or not 0<info.get('size',0)<=CFG['max_bytes']: continue
                src=LIB/'_cache'/(k+'.audio'); dst=LIB/'_pendentes'/(k+'.mp3')
                try:
                    src.write_bytes(request(info['url'],CFG['max_bytes'])); length=duration(src)
                    if length<args.duracao: continue
                    convert(src,dst)
                except (subprocess.CalledProcessError,ValueError) as e: print('Audio rejeitado:',e); continue
                finally: src.unlink(missing_ok=True)
                v={'titulo':page['title'],'fonte':info.get('descriptionurl',''),'licenca':license,'url_licenca':get('LicenseUrl'),'autor':get('Artist'),'categoria':args.categoria,'status':'pendente','arquivo':dst.relative_to(LIB).as_posix(),'duracao':length,'usos':0}; catalog[k]=v; save(CAT,catalog); pending.append((k,v))
            if len(pending)>=CFG['max_candidatas']: break
    for k,v in pending: print('Candidata:',k,LIB/v['arquivo'],'Fonte:',v['fonte'])
    print('Ouça e confira as licencas; use --aprovar ID ou --reprovar ID. Nenhuma trilha pendente sera usada automaticamente.')
if __name__=='__main__': main()
