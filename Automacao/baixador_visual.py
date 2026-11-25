"""PIV-001: importa uma fotografia baixada manualmente; sem acesso a rede."""
import argparse, hashlib, json, re, shutil
from pathlib import Path
from PIL import Image, ImageOps

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--perfil',default='despertar_palavra'); p.add_argument('--selecao',type=Path,required=True)
    p.add_argument('--id',type=int,required=True); p.add_argument('--arquivo',type=Path,required=True)
    a=p.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9_-]+',a.perfil): p.error('Perfil invalido')
    try:
        fotos=json.loads(a.selecao.read_text(encoding='utf-8-sig'))
        f=next((f for f in fotos if f['id']==a.id and f['provedor']=='pixabay'),None)
        if not f: p.error('ID nao consta na selecao')
        s=f['sentimento']
        if not re.fullmatch(r'[a-zA-Z0-9_-]+',s): p.error('Sentimento invalido')
        with Image.open(a.arquivo) as im:
            im.load(); w,h=ImageOps.exif_transpose(im).size; formato=im.format
        ext={'JPEG':'.jpg','PNG':'.png','WEBP':'.webp'}.get(formato)
        if not ext: p.error('Formato nao suportado')
        raiz=Path('Banco_Visual')/a.perfil; cat=raiz/'catalogo_visual.json'
        registros=json.loads(cat.read_text(encoding='utf-8')) if cat.exists() else []
        adequado=w>=1080 and h>=1920 and h>w
        status='pendente_licenca' if adequado else 'resolucao_insuficiente'
        pasta=raiz/('pendentes_licenca' if adequado else status)/s; pasta.mkdir(parents=True,exist_ok=True)
        destino=pasta/f'pixabay_{a.id}{ext}'
        digest=hashlib.sha256(a.arquivo.read_bytes()).hexdigest()
        for r in registros:
            if r.get('sha256')==digest and r.get('id')!=a.id: p.error('Imagem duplicada em outro ID')
        if destino.exists() and hashlib.sha256(destino.read_bytes()).hexdigest()!=digest: p.error('Destino existente com conteudo diferente; nao sobrescrito')
        if not destino.exists(): shutil.copyfile(a.arquivo,destino)
        r=dict(f,aprovacao_visual=True,liberado_producao=False,status=status,arquivo=destino.relative_to(raiz).as_posix(),largura_baixada=w,altura_baixada=h,sha256=digest,licenca='pendente de verificacao individual',origem_download='manual')
        registros=[x for x in registros if (x.get('provedor'),x.get('id'))!=('pixabay',a.id)]+[r]
        tmp=cat.with_suffix('.tmp'); tmp.write_text(json.dumps(registros,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(cat)
        print(f'{w} x {h} | {status} | {destino}')
    except (OSError,ValueError,KeyError,TypeError) as e: p.exit(1,f'Falha na importacao: {e}\n')
if __name__=='__main__': main()
