"""Modo musical reutilizavel, sem chamadas de narracao."""
import subprocess, math, os, json
from tempfile import TemporaryDirectory
from time import perf_counter
from pathlib import Path
from motor_capa import gerar_capa
from plano_visual import plano, duracoes_visuais
from publicacao import resolver_nome_final
from estetica_biblica import destacar_divindades

def ff(*args, cwd=None):
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-filter_complex_threads','1',*map(str,args)],check=True,cwd=cwd)

def produzir_musical(args, project, manifest, cfg, scene_sources):
    cenas = manifest['cenas']
    if not cenas:
        raise ValueError('O manifesto musical nao possui cenas')
    _validar_producao_modular(args)

    jobs = []
    if args.producao in ('curtos', 'ambos'):
        indices = [args.cena - 1] if args.cena is not None else range(len(cenas))
        jobs.extend((i, f'Curto {i + 1:02}') for i in indices)
    if args.producao in ('completo', 'ambos'):
        jobs.append((None, 'Video completo'))

    cfg_producao = {**cfg, 'capa': {**cfg.get('capa', {}), 'ativada': False}}
    args = type(args)(**vars(args), producao_modular=True)
    tema = manifest.get('video', args.video)
    start = perf_counter()
    concluidos = []
    print(f'{tema} | {len(jobs)} video(s)', flush=True)
    for numero, (indice, nome) in enumerate(jobs, 1):
        prefixo = f'[{numero}/{len(jobs)}] {nome}'
        print(f'{prefixo} | iniciando', flush=True)
        try:
            caminho = render_musical(
                args, project, manifest, cfg_producao, scene_sources, cena_curta=indice
            )
        except Exception:
            print(f'\U0001f534 ATENCAO - ERRO NA EXECUCAO | {tema} | {prefixo} | '
                  f'{len(concluidos)} concluido(s) em {perf_counter() - start:.1f}s', flush=True)
            for concluido in concluidos:
                print(concluido, flush=True)
            raise
        concluidos.append(caminho)
        print(f'{prefixo} | concluido | {caminho} | {numero / len(jobs):.0%}', flush=True)

    print(f'100% | PRODUCAO CONCLUIDA | {perf_counter() - start:.1f}s', flush=True)
    return concluidos


def _validar_producao_modular(args):
    experimentos = (
        'MOTOR_MUSICAL_TESTE_COMBINADO', 'MOTOR_MUSICAL_TESTE_QUANTIDADE',
        'MOTOR_MUSICAL_TESTE_ABERTURA', 'MOTOR_MUSICAL_TESTE_DESLOCAMENTO',
    )
    opcoes = ('MOTOR_MUSICAL_AUTO_QUANTIDADE', 'MOTOR_MUSICAL_VIDEO_COMPLETO',
              'MOTOR_MUSICAL_OTIMIZAR')
    if (args.sem_musica or any(os.environ.get(nome) for nome in experimentos)
            or any(os.environ.get(nome) == '1' for nome in opcoes)):
        raise ValueError('Producao modular incompativel com previas e experimentos musicais')


def render_musical(
    args, project, manifest, cfg, scene_sources,
    *, cena_curta=None
):
    if cena_curta is not None:
        if type(cena_curta) is not int or not 0 <= cena_curta < len(manifest['cenas']):
            raise ValueError('Indice original da cena fora dos limites')
        _validar_producao_modular(args)
    with TemporaryDirectory(prefix='techmind_musical_') as temp:
        return _render_musical(args, project, manifest, cfg, scene_sources, Path(temp), cena_curta)


def _render_musical(args, project, manifest, cfg, scene_sources, temp, cena_curta):
    w,fps=args.width,args.fps
    h=w*16//9
    dest=project/'06_Exportacao_Final'
    if cena_curta is not None:
        dest = dest / 'curtos'
    dest.mkdir(parents=True, exist_ok=True)
    settings={**cfg.get('musical',{}),**manifest.get('musical',{})}
    settings={**settings,**settings.get('ajustes_por_video',{}).get(manifest.get('video',args.video),{}),**manifest.get('musical',{})}
    # A abertura normal segue o ritmo musical, sem alvo fixo herdado.
    # Testes explicitos de quantidade ainda podem definir seu proprio alvo.
    settings.pop("alvo_primeira_transicao", None)
    scenes=manifest['cenas']; frames=[round(float(s['duracao_segundos'])*fps) for s in scenes]
    combinado=os.environ.get("MOTOR_MUSICAL_TESTE_COMBINADO", "").upper()
    automatico=os.environ.get("MOTOR_MUSICAL_AUTO_QUANTIDADE", "0")=="1"
    if automatico and combinado: raise ValueError("Use modo automatico ou combinado, nao ambos")
    completo=os.environ.get("MOTOR_MUSICAL_VIDEO_COMPLETO", "0")=="1"
    if completo and not combinado: raise ValueError("Video completo requer teste combinado A-E")
    if combinado and combinado not in ("A","B","C","D","E"): raise ValueError("Teste combinado deve ser A-E")
    items,groups=plano(manifest,settings)
    if cena_curta is not None:
        segundos = cfg.get('producao_modular', {}).get('duracao_curto_segundos', 11)
        if (type(segundos) not in (int, float) or not math.isfinite(segundos)
                or segundos <= 0):
            raise ValueError('duracao_curto_segundos deve ser numerica, finita e positiva')
        scenes = [scenes[cena_curta]]
        frames = [round(segundos * fps)]
        groups = [groups[cena_curta]]
        # Cortes absolutos do completo podem ser incompativeis com a nova duracao.
        settings.pop('transicoes_por_cena', None)
    if combinado in ("B","C","D"):
        anterior=len(groups[0])
        extra=2 if combinado=="D" else 1
        settings["imagens_extras_inicio"]=int(settings.get("imagens_extras_inicio",0))+extra
        items,groups=plano(manifest,settings)
        if len(groups[0])!=anterior+extra: raise ValueError("Plano visual nao forneceu a quantidade adicional solicitada")
        print(f"Imagens na abertura: {anterior} -> {len(groups[0])}",flush=True)
    quantidade=os.environ.get("MOTOR_MUSICAL_TESTE_QUANTIDADE", "").upper()
    if quantidade:
        opcoes={"A":5,"B":4,"C":3}
        if quantidade not in opcoes: raise ValueError("Teste de quantidade deve ser A, B ou C")
        if not groups or len(groups[0])<opcoes[quantidade]: raise ValueError("Imagens insuficientes para teste")
        groups[0]=groups[0][:opcoes[quantidade]]
    multi=any(len(g)>1 for g in groups)
    overlap=round(float(settings.get('transicao_visual_segundos',args.transicao_segundos))*fps) if multi else round(args.transicao_segundos*fps)
    variant=os.environ.get("MOTOR_MUSICAL_VARIANTE", "B").upper()
    if variant not in ("A","B"): raise ValueError("Variante deve ser A ou B")
    if cena_curta is None and multi and settings.get("sincronizar_imagens_com_musica"): overlap=0 if variant=="A" else overlap
    if not scenes or any(n<=overlap for n in frames): raise ValueError('Duracao de cena invalida')
    total=(sum(frames)-(0 if multi else overlap*(len(frames)-1)))/fps
    music = None
    if cena_curta is None:
        music=(project/'03_Audio'/settings.get('arquivo','trilha_sonora.mp3')).resolve()
        if not music.is_relative_to((project/'03_Audio').resolve()): raise ValueError('Caminho de audio invalido')
        if not args.sem_musica and not music.is_file(): raise FileNotFoundError(music)
    zoom=float(cfg.get('movimento_visual',{}).get('zoom_maximo',1.025))
    if not cfg.get('movimento_visual',{}).get('ativado',True): zoom=1
    framing=settings.get('enquadramento', 'legado')
    if framing not in ('legado', 'sem_cortes'): raise ValueError('Enquadramento musical invalido')
    blur=float(settings.get('desfoque_sigma',24)) * w/540
    if not math.isfinite(blur) or blur<0: raise ValueError('Desfoque invalido')
    suavizacao=float(settings.get('suavizacao_borda_px',0)) * w/1080
    if not math.isfinite(suavizacao) or suavizacao<0: raise ValueError('Suavizacao invalida')
    preview=os.environ.get("MOTOR_MUSICAL_TESTE_ABERTURA", "").upper()
    testes={"A":0.540,"B":0.695,"C":0.890,"D":1.199}
    if quantidade and preview: raise ValueError("Use apenas um modo de teste")
    if preview and preview not in testes: raise ValueError("Teste de abertura deve ser A, B, C ou D")
    if (preview or quantidade) and (not multi or args.sem_musica or not settings.get("sincronizar_imagens_com_musica")): raise ValueError("Teste requer sincronizacao musical ativa")
    if preview or quantidade: settings["fade_video_inicio_segundos"]=0; overlap=0
    if quantidade in ("B","C"): settings["alvo_primeira_transicao"]=1.2
    deslocamento=os.environ.get("MOTOR_MUSICAL_TESTE_DESLOCAMENTO", "").upper()
    offsets={"A":0,"B":0.25,"C":0.5,"D":0.75,"E":1.0,"F":0.15,"G":0.20,"H":0.25,"I":0.30,"J":0.35}
    if deslocamento:
        if deslocamento not in offsets or preview or quantidade or not multi or args.sem_musica or not settings.get("sincronizar_imagens_com_musica"):
            raise ValueError("Teste de deslocamento requer sincronizacao ativa, variante A-J e nenhum outro teste")
        settings["inicio_segundos"]=float(settings.get("inicio_segundos",0))+offsets[deslocamento]
        print(f"Inicio musical: {settings['inicio_segundos']:.2f}s",flush=True)
    otimizar=os.environ.get("MOTOR_MUSICAL_OTIMIZAR", "0")=="1"
    if otimizar and (preview or quantidade or deslocamento or not multi or args.sem_musica or not settings.get("sincronizar_imagens_com_musica")):
        raise ValueError("Otimizacao requer sincronizacao ativa e nenhum outro teste")
    if combinado:
        if preview or quantidade or deslocamento or otimizar or not multi or args.sem_musica or not settings.get("sincronizar_imagens_com_musica"):
            raise ValueError("Teste combinado requer sincronizacao ativa e nenhum outro teste")
        if combinado in ("A","B"):
            settings["inicio_segundos"]=float(settings.get("inicio_segundos",0))+.4
        else: otimizar=True
    if automatico and (preview or quantidade or deslocamento or otimizar or not multi or args.sem_musica or not settings.get("sincronizar_imagens_com_musica")):
        raise ValueError("Selecao automatica requer sincronizacao ativa e nenhum outro teste")
    candidatos=[]; descartados=[]; cache_ataques={}
    if automatico:
        original=len(groups[0])
        for extra in (0,1,2):
            cfg_c={**settings,"imagens_extras_inicio":int(settings.get("imagens_extras_inicio",0))+extra}
            it,gr=plano(manifest,cfg_c)
            if len(gr[0])!=original+extra:
                descartados.append(dict(extra=extra,motivo="Quantidade nao fornecida pelo plano")); continue
            faltas=[]
            for idx in dict.fromkeys(i for g in gr for i in g):
                try:
                    src=scene_sources(project,it[idx],idx+1)
                    if len(src)!=1 or src[0].suffix.lower() not in ('.jpg','.jpeg','.png') or not src[0].is_file(): raise ValueError(f"Fotografia invalida: {src}")
                except (FileNotFoundError,ValueError) as exc: faltas.append(str(exc))
            if faltas:
                descartados.append(dict(extra=extra,motivo=faltas)); print(f"Candidato +{extra} descartado: {faltas}",flush=True); continue
            candidatos.append((extra,cfg_c,it,gr))
        if not candidatos: raise FileNotFoundError(f"Nenhum candidato disponivel: {descartados}")
        otimizar=True
    ranking=[]
    visual=[]; report=[]
    if cena_curta is None and multi and settings.get('sincronizar_imagens_com_musica') and not args.sem_musica:
        from sincronizador_musical import ataques, planejar
        base=float(settings.get('inicio_segundos',0))
        def avaliar(delta):
            chave=(base+delta,total,settings.get('fade_audio_inicio_segundos',2))
            if chave not in cache_ataques: cache_ataques[chave]=ataques(music,*chave)
            peaks=cache_ataques[chave].copy()
            cuts,report=planejar(peaks,frames,groups,fps,settings)
            edges=[0,*[round(t*fps-overlap/2) for t in cuts],sum(frames)]
            if any(b-a<=overlap for a,b in zip(edges,edges[1:])):
                return None
            targets=[0,*[r['alvo'] for r in report],total]
            centers=[0,*[(e+overlap/2)/fps for e in edges[1:-1]],total]
            ratios=[(b-a)/(d-c) for a,b,c,d in zip(centers,centers[1:],targets,targets[1:])]
            regularidade=math.sqrt(sum((r-1)**2 for r in ratios)/len(ratios))
            curtos=sum(max(0,0.75-r)**2 for r in ratios)/len(ratios)
            falhas=sum(not r['detectado'] for r in report)/max(1,len(report))
            score=regularidade+2*curtos+falhas
            if combinado=="E": score+=2*max(abs(r-1) for r in ratios)+4*curtos
            ranking.append(dict(deslocamento=delta,inicio=base+delta,pontuacao=score,regularidade=regularidade,penalidade_curtos=2*curtos,penalidade_sem_acento=falhas))
            print(f"Deslocamento {delta:.2f}s | pontuacao {score:.4f}",flush=True)
            return score,delta,cuts,report
        def buscar():
            resultados=[]; vistos=set()
            def testar(delta):
                delta=round(delta,2)
                if delta<0 or delta>1 or delta in vistos: return
                vistos.add(delta)
                resultado=avaliar(delta)
                if resultado is not None: resultados.append(resultado)
            for delta in (0,.25,.5,.75,1): testar(delta)
            if not resultados: return None
            melhor=min(resultados,key=lambda r:(r[0],r[1]))[1]
            for i in range(-4,5): testar(melhor+i*.05)
            return min(resultados,key=lambda r:(r[0],r[1]))
        if otimizar:
            if automatico:
                vencedores=[]
                for extra,settings,items,groups in candidatos:
                    print(f"Candidato +{extra}: {len(groups[0])} imagens na abertura",flush=True)
                    antes=len(ranking)
                    resultado=buscar()
                    for registro in ranking[antes:]: registro.update(imagens_adicionais=extra,imagens_abertura=len(groups[0]))
                    if resultado is not None: vencedores.append((resultado,extra,settings,items,groups))
                    else: descartados.append(dict(extra=extra,motivo="Nenhum plano musical valido"))
                if not vencedores: raise ValueError("Nenhum plano musical valido")
                resultado,extra,settings,items,groups=min(vencedores,key=lambda v:(v[0][0],v[1],v[0][1]))
                print(f"Quantidade vencedora: {len(groups[0])} (+{extra})",flush=True)
            else: resultado=buscar()
            if resultado is None: raise ValueError("Nenhum plano musical valido")
            score,delta,cuts,report=resultado
            settings['inicio_segundos']=base+delta
            print(f"VENCEDOR: inicio {base+delta:.2f}s | pontuacao {score:.4f}",flush=True)
        else:
            peaks=ataques(music,base,total,settings.get('fade_audio_inicio_segundos',2))
            cuts,report=planejar(peaks,frames,groups,fps,settings)
        if preview:
            cuts[0]=testes[preview]
            report[0].update(centro=cuts[0], detectado=False, calibracao_manual=True)
        edges=[0,*[round(t*fps-overlap/2) for t in cuts],sum(frames)]
        indices=[i for group in groups for i in group]
        counts=[b-a for a,b in zip(edges,edges[1:])]
        if len(counts)!=len(indices) or any(n<=overlap for n in counts): raise ValueError('Plano musical invalido')
        visual=[(i,items[i],n) for i,n in zip(indices,counts)]
        for r,e in zip(report,edges[1:-1]): r['inicio_visual']=e/fps; r['centro_visual']=(e+overlap/2)/fps
    else:
        for scene_index,(group,n) in enumerate(zip(groups,frames)):
            indice_original = scene_index if cena_curta is None else cena_curta
            counts=duracoes_visuais(n,len(group),fps,settings,indice_original,overlap)
            visual.extend((i,items[i],count) for i,count in zip(group,counts))
    if preview or quantidade or deslocamento or (combinado and not completo):
        limite=round((12 if combinado else 8)*fps); restante=limite; trecho=[]
        for i,item,n in visual:
            if restante<=0: break
            trecho.append((i,item,min(n,restante))); restante-=n
        visual=trecho
        report=[r for r in report if r["inicio_visual"]<(12 if combinado else 8)]
    clips=[]; visual_frames=[]
    # Verifica todos os arquivos antes de iniciar o FFmpeg.
    missing=[]; resolved={}
    for index,s,n in visual:
        try:
            sources=scene_sources(project,s,index+1)
            if len(sources)!=1 or sources[0].suffix.lower() not in ('.jpg','.jpeg','.png'): raise ValueError('Uma fotografia por cena')
            resolved[index]=sources
        except (FileNotFoundError,ValueError) as exc: missing.append(str(exc))
    if missing: raise FileNotFoundError('Imagens pendentes: '+ '; '.join(missing))
    elapsed_frames=0
    for i,(_,_,count) in enumerate(visual):
        if i: print(f"Transicao {i}: {elapsed_frames/fps:.3f}s a {(elapsed_frames+overlap)/fps:.3f}s",flush=True)
        elapsed_frames+=count if multi else count-overlap
    for i,(index,s,n) in enumerate(visual,1):
        if multi and i<len(visual): n+=overlap
        visual_frames.append(n)
        sources=resolved[index]
        if len(sources)!=1 or sources[0].suffix.lower() not in ('.jpg','.jpeg','.png'): raise ValueError('Modo musical inicial: uma fotografia por cena')
        out=temp/f'cena_{i:03}.mp4'; clips.append(out)
        graph=f'[0:v]split=2[b][f];[b]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},gblur=sigma=24[bg];[f]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,scale={w*2}:{h*2},zoompan=z=\'1+({zoom}-1)*on/{max(1,n-1)}\':x=\'iw/2-iw/zoom/2\':y=\'ih/2-ih/zoom/2\':d={n}:s={w}x{h}:fps={fps},format=yuv420p'
        if framing == 'sem_cortes':
            # Foto integral no maior retangulo possivel; movimento apenas no fundo.
            graph=(f'[0:v]split=2[b][f];[b]scale={w*2}:{h*2}:force_original_aspect_ratio=increase,'
                   f'crop={w*2}:{h*2},gblur=sigma={blur*2},setsar=1,'
                   f"zoompan=z='1+({zoom}-1)*on/{max(1,n-1)}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={n}:s={w}x{h}:fps={fps}[bg];"
                   f'[f]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[fg];'
                   '[bg][fg]overlay=(W-w)/2:(H-h)/2:repeatlast=1,setsar=1,format=yuv420p')
        if framing == 'sem_cortes' and suavizacao>0:
            # Suaviza somente os eixos onde existe fundo exposto.
            r=f'{suavizacao:.6f}'
            ax=f'if(lt(W,{w}),clip(min(X,W-1-X)/min({r},max(1,(W-1)/2)),0,1),1)'
            ay=f'if(lt(H,{h}),clip(min(Y,H-1-Y)/min({r},max(1,(H-1)/2)),0,1),1)'
            alpha=f'255*min({ax},{ay})'
            graph=graph.replace('setsar=1[fg];',f"setsar=1,format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{alpha}'[fg];")
        ff('-i',sources[0],'-filter_complex',graph,'-frames:v',n,'-an','-c:v','libx264','-threads','2','-preset','veryfast','-crf','22',out)
        percentual_imagens = 100 * i / len(visual)
        print(
            f'[{i}/{len(visual)}] Imagem pronta | '
            f'Preparacao visual: {percentual_imagens:.0f}%',
            flush=True
        )
    def stamp(t):
        cs=round(t*100); return f'{cs//360000}:{cs//6000%60:02}:{cs//100%60:02}.{cs%100:02}'
    ass='[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Texto,Arial,55,&H00FFFFFF,&H00FFFFFF,&H00213349,&H00213349,-1,0,0,0,100,100,0,0,3,12,0,2,90,90,240,1\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    if settings.get('legenda_transparente', False):
        ass=ass.replace('&H00213349,&H00213349,-1,0,0,0,100,100,0,0,3,12,0,2,90,90,240,1', '&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,2.5,1.5,2,90,90,240,1')
    serif = settings.get('legenda_serifada', False)
    if serif:
        font = settings.get('fonte_versiculo', 'Times New Roman')
        size = int(settings.get('tamanho_versiculo', 64))
        ass = ass.replace('Style: Texto,Arial,55,', f'Style: Texto,{font},{size},')
        ass = ass.replace('1,2.5,1.5,2,90,90,240,1', '1,0.8,2,2,100,100,180,1')
    estetica=settings.get('estetica_biblica',False)
    def cor_ass(rgb,opacity=1):
        rgb=rgb.lstrip('#'); a=round(255*(1-max(0,min(1,float(opacity)))))
        return f'&H{a:02X}{rgb[4:6]}{rgb[2:4]}{rgb[:2]}&'
    if estetica:
        primary=cor_ass(settings.get('cor_texto','#FFF8E8'))
        shadow=cor_ass('#000000',settings.get('opacidade_sombra',.8))
        ass=ass.replace('&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1',f'{primary},{primary},{shadow},{shadow},0')
    def sombra():
        return r'{\bord'+str(settings.get('contorno_legenda',1.5))+r'\shad'+str(settings.get('distancia_sombra',3))+r'\blur'+str(settings.get('desfoque_sombra',2))+r'}' if estetica else ''
    elapsed=0
    for idx,(s,n) in enumerate(zip(scenes,frames)):
        def clean(t):
            return t.replace(chr(92),'').replace('{','').replace('}','').replace('\n',r'\N')
        start=elapsed if multi or cena_curta is not None else elapsed+.5
        end=elapsed+n/fps if multi or cena_curta is not None else elapsed+n/fps-.5
        def event(text, begin, finish):
            return f'Dialogue: 0,{stamp(begin)},{stamp(finish)},Texto,,0,0,0,,'+r'{\fad(300,300)}'+sombra()+text+'\n'
        if s.get('pergunta_abertura'):
            split=start+float(s.get('duracao_pergunta_abertura',5))
            if split>=end: raise ValueError('Pergunta de abertura excede a cena')
            abertura = destacar_divindades(
                s['pergunta_abertura'],
                settings,
                clean,
                s.get('exclusoes_destaque_divino', [])
            )
            ass+=event((r'{\fn'+settings.get('fonte_auxiliar','Cardo')+'}' if estetica else '')+abertura,start,split)
            start=split
        finish=end
        if s.get('pergunta_encerramento') and not (estetica and s['pergunta_encerramento'].casefold()=='despertar pela palavra'):
            finish=end-float(s.get('duracao_pergunta_encerramento',5))
            if finish<=start: raise ValueError('Pergunta de encerramento excede a cena')
        txt = destacar_divindades(
            s.get('texto', ''),
            settings,
            clean,
            s.get('exclusoes_destaque_divino', [])
        )
        if s.get('referencia') and serif and settings.get('legenda_referencia_v2'):
            # Separate anchored events keep the rule and reference independent of wrapping.
            ass+=event(r'{\an2\pos(540,1510)\q0'+(r'\b'+str(settings.get('peso_versiculo',0)) if estetica else '')+'}'+txt,start,finish)
            if estetica:
                if settings.get('referencia_linhas_laterais', False):
                    from PIL import ImageFont

                    fonte_ref = settings.get(
                        'arquivo_fonte_referencia'
                    )

                    if not fonte_ref:
                        raise ValueError(
                            'Arquivo da fonte de referencia ausente'
                        )

                    tamanho = int(settings.get(
                        'tamanho_referencia', 54
                    ))

                    fonte = ImageFont.truetype(
                        fonte_ref, tamanho
                    )

                    largura = math.ceil(
                        fonte.getlength(s['referencia'])
                    )

                    gap = int(settings.get(
                        'espaco_linhas_referencia', 24
                    ))

                    comprimento = int(settings.get(
                        'comprimento_linhas_laterais', 90
                    ))

                    altura = int(settings.get(
                        'espessura_linhas_laterais', 2
                    ))

                    centro = 540
                    metade = math.ceil(largura / 2)

                    esquerda = centro - metade - gap
                    direita = centro + metade + gap

                    comprimento = min(
                        comprimento,
                        esquerda - 100,
                        980 - direita
                    )

                    cor = cor_ass(settings.get(
                        'cor_linhas_laterais', '#FFFFFF'
                    ))

                    if comprimento > 0:
                        for x in (
                            esquerda - comprimento,
                            direita
                        ):
                            tags = (
                                r'{\an7\pos('
                                + str(x)
                                + r',1590)\bord0\shad0\blur0\1c'
                                + cor
                                + r'\p1}'
                            )

                            desenho = (
                                f'm 0 0 l {comprimento} 0 '
                                f'{comprimento} {altura} '
                                f'0 {altura}'
                            )

                            ass += event(
                                tags + desenho,
                                start,
                                finish
                            )

                    ass += event(
                        r'{\an8\pos(540,1560)\i'
                        + str(int(bool(settings.get(
                            'referencia_italico', False
                        ))))
                        + r'\b0\fn'
                        + settings.get(
                            'fonte_referencia',
                            'Cormorant Garamond'
                        )
                        + r'\fs'
                        + str(tamanho)
                        + r'\1c'
                        + cor_ass(settings.get(
                            'cor_referencia', '#FFFFFF'
                        ))
                        + '}'
                        + clean(s['referencia']),
                        start,
                        finish
                    )
                else:
                    length=int(settings.get('comprimento_linha',640)); height=int(settings.get('espessura_linha',4))
                    rgb=settings.get('cor_dourada','#D4AF37'); opacity=float(settings.get('opacidade_linha',.9))
                    # Faixas contiguas com alpha progressivo nas extremidades.
                    for j in range(64):
                        x=round(j*length/64); x2=round((j+1)*length/64)
                        strength=min(1,(j+.5)/16,(63.5-j)/16)*opacity
                        color=cor_ass(rgb,strength)
                        tags=r'{\an7\pos('+str(540-length//2+x)+r',1535)\bord0\shad0\blur0\1c&H'+color[4:]+r'\1a&H'+color[2:4]+r'&\p1}'
                        ass+=event(tags+f'm 0 0 l {x2-x} 0 {x2-x} {height} 0 {height}',start,finish)
                    ass+=event(r'{\an8\pos(540,1560)\i'+str(int(bool(settings.get('referencia_italico',False))))+r'\b0\fn'+settings.get('fonte_referencia','Cinzel')+r'\fs'+str(settings.get('tamanho_referencia',54))+r'\1c'+cor_ass(rgb)+r'}'+clean(s['referencia']),start,finish)
            else:
                gold=settings.get('cor_linha','&H0033BDE8&')
                ass+=event(r'{\an7\pos(350,1535)\bord0\shad0\1c'+gold+r'\p1}m 0 0 l 380 0 380 5 0 5',start,finish)
                ass+=event(r'{\an8\pos(540,1560)\i1\b0\fs54}'+clean(s['referencia']),start,finish)
        else:
            if s.get('referencia'):
                txt+=r'\N{\i1\fs42}'+clean(s['referencia'])+r'{\i0}'
            if txt: ass+=event(txt,start,finish)
        if s.get('pergunta_encerramento'):
            closing = destacar_divindades(
                s['pergunta_encerramento'],
                settings,
                clean,
                s.get('exclusoes_destaque_divino', [])
            )
            if estetica and closing.casefold()=='despertar pela palavra': closing=''
            if closing: ass+=event(closing if estetica else closing+r'\N{\i1\fs42}Despertar pela Palavra',finish,end)
        elapsed+=(n-(0 if multi else overlap))/fps
    if estetica and settings.get('assinatura_fixa',True):
        alpha=cor_ass(settings.get('cor_texto','#FFF8E8'),settings.get('opacidade_assinatura_legivel',.95))[2:4]
        tags=r'{\an2\pos(540,'+str(settings.get('altura_assinatura',1788))+r')\fn'+settings.get('fonte_auxiliar','Cardo')+r'\fs'+str(settings.get('tamanho_assinatura',24))+r'\b0\fsp3\bord1.8\shad2\blur0.5\1c'+cor_ass(settings.get('cor_texto','#FFF8E8'))+r'\1a&H'+alpha+r'&\3c&H000000&\4c&H000000&\3a&H00&\4a&H30&}'
        ass+=f'Dialogue: 1,0:00:00.00,{stamp(total)},Texto,,0,0,0,,'+tags+'DESPERTAR PELA PALAVRA\n'
    (temp/'textos.ass').write_text(ass,encoding='utf-8-sig')
    inputs=[]; filters=[]
    for i,p in enumerate(clips):
        inputs+=['-i',p]; filters.append(f'[{i}:v]settb=AVTB,setpts=PTS-STARTPTS[v{i}]')
    last='v0'; elapsed=visual_frames[0]/fps
    for i in range(1,len(clips)):
        label=f'x{i}'
        if overlap: filters.append(f'[{last}][v{i}]xfade=transition=fade:duration={overlap/fps}:offset={elapsed-overlap/fps}[{label}]')
        else: filters.append(f'[{last}][v{i}]concat=n=2:v=1:a=0[{label}]')
        last=label; elapsed+=(visual_frames[i]-overlap)/fps
    fade_inicio = float(settings.get("fade_video_inicio_segundos", 0.5))
    fade_inicio_filtro = f",fade=t=in:d={fade_inicio}" if fade_inicio > 0 else ""
    filters.append(f'[{last}]ass=textos.ass{fade_inicio_filtro},fade=t=out:st={max(0,total-1)}:d=1,format=yuv420p[out]')
    if cena_curta is not None:
        fallback = dest / f'Cena_{cena_curta + 1:02}.mp4'
        target = resolver_nome_final(dest, scenes[0], fallback, proteger_original=True)
        with TemporaryDirectory(prefix='exportacao_', dir=dest) as scratch:
            staged = Path(scratch) / target.name
            print('Codificacao FFmpeg iniciada', flush=True)
            ff(
                *inputs,
                '-filter_complex', ';'.join(filters),
                '-map', '[out]',
                '-an',
                '-t', total,
                '-c:v', 'libx264',
                '-threads', '2',
                '-preset', 'veryfast',
                '-crf', '22',
                '-movflags', '+faststart',
                staged,
                cwd=temp
            )
            if not staged.is_file() or not staged.stat().st_size:
                raise RuntimeError('FFmpeg nao gerou o MP4 curto')
            os.link(staged, target)
        return target

    proteger = getattr(args, 'producao_modular', False)
    if proteger:
        with TemporaryDirectory(prefix='exportacao_', dir=dest) as scratch:
            return _exportar_completo(
                args, cfg, manifest, settings, temp, dest, Path(scratch), clips,
                inputs, filters, music, total, w, h, multi, report, variant,
                framing, suavizacao, estetica, quantidade, preview, deslocamento,
                combinado, completo, otimizar, automatico, groups, extra if automatico else None,
                score if automatico else None, delta if automatico else None,
                descartados, ranking
            )
    return _exportar_completo(
        args, cfg, manifest, settings, temp, dest, dest, clips,
        inputs, filters, music, total, w, h, multi, report, variant,
        framing, suavizacao, estetica, quantidade, preview, deslocamento,
        combinado, completo, otimizar, automatico, groups, extra if automatico else None,
        score if automatico else None, delta if automatico else None,
        descartados, ranking
    )


def _exportar_completo(
    args, cfg, manifest, settings, temp, dest, output_dir, clips,
    inputs, filters, music, total, w, h, multi, report, variant, framing,
    suavizacao, estetica, quantidade, preview, deslocamento, combinado,
    completo, otimizar, automatico, groups, extra, score, delta, descartados, ranking
):
    proteger = output_dir != dest
    audio=['-f','lavfi','-i','anullsrc=r=48000:cl=stereo'] if args.sem_musica else ['-stream_loop','-1','-ss',str(settings.get('inicio_segundos',0)),'-i',music]
    target=dest/f'{cfg.get("canal",{}).get("prefixo","Video")}_{manifest.get("video",args.video)}_musical_{w}x{h}{"_sem_musica" if args.sem_musica else ""}.mp4'
    if multi and settings.get('sincronizar_imagens_com_musica'):
        target=target.with_name(target.stem+'_V21_'+variant+target.suffix)
        if framing == 'sem_cortes' and suavizacao>0: target=target.with_name(target.stem+'_BORDA_SUAVE'+target.suffix)
        if estetica: target=target.with_name(target.stem+('_LEGENDAS_TESTE_02' if settings.get('peso_versiculo') else '_LEGENDAS_TESTE')+target.suffix)
        if quantidade: target=target.with_name(target.stem+"_V23_QUANTIDADE_"+quantidade+target.suffix)
        if preview: target=target.with_name(target.stem+"_V22_TESTE_"+preview+target.suffix)
        if deslocamento: target=target.with_name(target.stem+"_DESLOCAMENTO_"+deslocamento+target.suffix)
        if combinado: target=target.with_name(target.stem+"_COMBINADO_"+combinado+("_COMPLETO" if completo else "")+target.suffix)
        if otimizar:
            if automatico:
                target=target.with_name(target.stem+"_AUTO_QUANTIDADE"+target.suffix)
                target.with_name(target.stem+"_selecao.json").write_text(json.dumps(dict(imagens_abertura=len(groups[0]),imagens_adicionais=extra,deslocamento=delta,pontuacao=score,descartados=descartados),indent=2),encoding="utf-8")
            elif not combinado: target=target.with_name(target.stem+"_OTIMIZADO"+target.suffix)
            target.with_name(target.stem+"_ranking.json").write_text(json.dumps(sorted(ranking,key=lambda r:r['pontuacao']),indent=2),encoding='utf-8')
        if not (preview or quantidade or deslocamento or combinado or args.sem_musica or otimizar):
            target = resolver_nome_final(dest, manifest, target, proteger_original=proteger)
        (output_dir / target.name).with_suffix('.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    if not (multi and settings.get('sincronizar_imagens_com_musica')):
        if not (preview or quantidade or deslocamento or combinado or args.sem_musica or otimizar):
            target = resolver_nome_final(dest, manifest, target, proteger_original=proteger)
    print('Codificacao FFmpeg iniciada', flush=True)
    ff(*inputs,*audio,'-filter_complex',';'.join(filters),'-map','[out]','-map',f'{len(clips)}:a:0','-af',f'volume={settings.get("volume",0.85)},afade=t=in:d={float(settings.get("fade_audio_inicio_segundos",2))},afade=t=out:st={max(0,total-3)}:d=3','-t',min(12,total) if combinado and not completo else min(8,total) if (preview or quantidade or deslocamento) else total,'-c:v','libx264','-threads','2','-preset','veryfast','-crf','22','-c:a','aac','-b:a','192k','-movflags','+faststart',output_dir / target.name,cwd=temp)
    if proteger:
        staged = output_dir / target.name
        if not staged.is_file() or not staged.stat().st_size:
            raise RuntimeError('FFmpeg nao gerou o MP4 completo')
        staged_report = staged.with_suffix('.json')
        final_report = target.with_suffix('.json')
        if staged_report.is_file():
            os.link(staged_report, final_report)
        try:
            os.link(staged, target)
        except OSError:
            if staged_report.is_file():
                final_report.unlink()
            raise
    elif not (preview or quantidade or deslocamento or combinado or args.sem_musica):
        gerar_capa(target, cfg)
    print('VIDEO GERADO:',target,flush=True)
    return target
