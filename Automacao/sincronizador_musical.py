"""Detecta ataques no audio efetivamente selecionado, sem chamadas externas."""
import subprocess
import math
import numpy as np


def ataques(music, inicio, total, fade=0.05):
    raw=subprocess.check_output(['ffmpeg','-v','error','-stream_loop','-1','-ss',str(inicio),'-i',str(music),'-t',str(total),'-vn','-af',f'afade=t=in:d={fade}','-ac','1','-ar','22050','-f','f32le','-'])
    y=np.frombuffer(raw,dtype='<f4'); sr=22050; hop=220; size=1024
    if len(y)<size: return []
    windows=np.lib.stride_tricks.sliding_window_view(y,size)[::hop]
    spec=np.log1p(100*np.abs(np.fft.rfft(windows*np.hanning(size),axis=1)))
    flux=np.maximum(np.diff(spec,axis=0),0).mean(axis=1)
    if not len(flux) or flux.max()<1e-8: return []
    floor=np.median(flux)+0.5*np.median(np.abs(flux-np.median(flux)))
    peaks=[]
    for i in range(1,len(flux)-1):
        if flux[i]>=floor and flux[i]>=flux[i-1] and flux[i]>flux[i+1]:
            t=(i+1)*hop/sr+size/(2*sr)
            if peaks and t-peaks[-1][0]<0.12:
                if flux[i]>peaks[-1][1]: peaks[-1]=(t,float(flux[i]))
            else: peaks.append((t,float(flux[i])))
    return peaks


def escolher(peaks, alvo, janela, minimo, maximo):
    candidates=[(t,s) for t,s in peaks if minimo<=t<=maximo and abs(t-alvo)<=janela]
    if not candidates: return min(max(alvo,minimo),maximo),False
    scale=max(s for _,s in candidates)
    return max(candidates,key=lambda p:p[1]/scale-0.65*abs(p[0]-alvo)/max(janela,0.01))[0],True


def planejar(peaks, frames, groups, fps, settings):
    """Escolhe acentos com apoio de periodicidade; fallback em audio irregular."""
    total=sum(frames)/fps
    if peaks:
        times=np.array([t for t,s in peaks]); strengths=np.array([s for t,s in peaks]); strengths/=max(strengths.max(),1e-9)
        grid=np.arange(0,total+.02,.01); envelope=np.zeros(len(grid))
        for t,s in zip(times,strengths):
            k=round(t*100)
            if k<len(grid): envelope[k]=s
        ac=np.correlate(envelope,envelope,'full')[len(grid)-1:]
        lag=30+int(np.argmax(ac[30:101])) if len(ac)>101 else 0
        period=lag/100 if lag and ac[lag]>0.12*ac[0] else 0
        weighted=[]
        for t,s in zip(times,strengths):
            support=sum(float(np.max(strengths[np.abs(times-(t+d*period))<.045],initial=0)) for d in (-2,-1,1,2))/4 if period else 0
            weighted.append((float(t),float(s*(1+support))))
    else: weighted=[]; period=0
    print(f'Pulso estimado: {60/period:.1f} BPM' if period else 'Pulso indefinido: usando acentos locais',flush=True)
    targets=[]; base=0
    # Sem alvo antecipado por padrao; testes explicitos continuam disponiveis.
    first=settings.get('alvo_primeira_transicao')
    if first is not None: first=float(first)
    for si,(n,g) in enumerate(zip(frames,groups)):
        length=n/fps; count=len(g)
        if si: targets.append(base)
        targets.extend(base+t for t in ([first+(length-first)*j/(count-1) for j in range(count-1)] if si==0 and count>2 and first is not None else [length*j/count for j in range(1,count)]))
        base+=length
    window=float(settings.get('janela_sincronizacao_segundos',.48)); margin=.35; prev=0; cuts=[]; report=[]
    for j,target in enumerate(targets):
        lo=prev+margin; hi=total-margin*(len(targets)-j)
        candidates=[(t,s) for t,s in weighted if lo<=t<=hi and abs(t-target)<=window]
        if candidates:
            scale=max(s for t,s in candidates); center=max(candidates,key=lambda p:p[1]/scale-.25*abs(p[0]-target)/window)[0]
        else: center=min(max(target,lo),hi)
        cuts.append(center); prev=center; report.append({'alvo':target,'centro':center,'detectado':bool(candidates)})
    return cuts,report
