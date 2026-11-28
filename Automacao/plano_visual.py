"""Plano compartilhado: IDs originais estaveis, extras ao final."""
import math
from publicacao import obter_publicacao

def plano(manifest, settings):
    scenes=manifest['cenas']; step=float(settings.get('duracao_imagem_segundos',0))
    if not math.isfinite(step) or step<0: raise ValueError('Duracao de imagem invalida')
    items=[dict(s) for s in scenes]; groups=[]
    for i,s in enumerate(scenes):
        duration=float(s['duracao_segundos']); count=math.ceil(duration/step) if step and s.get('pesquisa_imagem') else 1
        group=[i]
        for j in range(1,count):
            group.append(len(items)); items.append({**s,'pasta':f"{s['pasta']}_Visual_{j+1:02}"})
        groups.append(group)
    # Extras novos ao final, sem renumerar IDs existentes.
    extra=int(settings.get("imagens_extras_inicio",0))
    if extra and groups and scenes[0].get("pesquisa_imagem"):
        for _ in range(extra):
            j=len(groups[0])+1; groups[0].append(len(items)); items.append({**scenes[0],"pasta":f"{scenes[0]['pasta']}_Visual_{j:02}"})
    publicacao = obter_publicacao(manifest)
    for item in items:
        item["contexto_publicacao"] = {
            "titulo": publicacao["titulo"],
            "descricao": publicacao["descricao"]
        }
    return items,groups


def duracoes_visuais(total, count, fps, settings, scene_index, overlap):
    """Tempos locais de inicio das dissolucoes; nao altera o texto nem os IDs."""
    custom=settings.get('transicoes_por_cena',{}).get(str(scene_index+1))
    if custom is None:
        cuts=[round(j*total/count) for j in range(1,count)]
    else:
        if len(custom)!=count-1: raise ValueError('Quantidade de transicoes diferente da quantidade de imagens')
        cuts=[round(float(t)*fps) for t in custom]
    edges=[0,*cuts,total]
    durations=[b-a for a,b in zip(edges,edges[1:])]
    if any(n<=overlap for n in durations): raise ValueError('Transicoes muito proximas ou fora da cena')
    return durations
