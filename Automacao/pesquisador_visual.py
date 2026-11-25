"""Construtor de pesquisas fotográficas PIV-001 (biblioteca padrão)."""
import argparse
import json
import unicodedata
from pathlib import Path
from urllib.parse import quote

ATMOSFERAS = dict(culpa='somber contemplative mood', medo='uncertain mysterious mood', solidao='quiet solitary mood', angustia='dramatic somber mood', reflexao='peaceful contemplative mood', arrependimento='quiet reflective mood', perdao='gentle hopeful mood', fe='reverent contemplative mood', esperanca='hopeful uplifting mood', paz='serene peaceful mood', liberdade='open uplifting mood', transformacao='hopeful transformative mood')

def normalizar(valor):
    return ''.join(c for c in unicodedata.normalize('NFKD', valor.casefold().strip()) if not unicodedata.combining(c))

def construir_pesquisas(perfil, sentimentos):
    cfg = perfil['identidade_visual']
    catalogo = cfg['catalogo_emocional']
    resultado = []
    vistos = set()
    for sentimento in sentimentos:
        chave = normalizar(sentimento)
        if chave not in catalogo:
            raise ValueError(f'Sentimento não cadastrado: {sentimento}. Disponíveis: {", ".join(catalogo)}')
        for elemento in catalogo[chave]:
            consulta = cfg['modelo_pesquisa'].format(elemento_visual=elemento, atmosfera_emocional=ATMOSFERAS.get(chave, 'contemplative mood'), tipo_iluminacao=cfg['iluminacao'])
            if consulta in vistos:
                continue
            vistos.add(consulta)
            resultado.append({'sentimento': chave, 'consulta': consulta, 'pexels': 'https://www.pexels.com/search/' + quote(consulta, safe='') + '/', 'pixabay': 'https://pixabay.com/images/search/' + quote(consulta, safe='') + '/', 'licenca': 'pendente de verificacao individual'})
    return {'padrao': cfg['id'], 'proporcao': cfg['proporcao'], 'resolucao_preferencial': cfg['resolucao_preferencial'], 'regras': cfg['regras'], 'pesquisas': resultado}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--perfil', default='despertar_palavra')
    parser.add_argument('--sentimentos', nargs='+', required=True)
    parser.add_argument('--saida', type=Path)
    args = parser.parse_args()
    try:
        caminho = Path(__file__).resolve().parent / 'perfis' / (args.perfil + '.json')
        perfil = json.loads(caminho.read_text(encoding='utf-8-sig'))
        resultado = construir_pesquisas(perfil, args.sentimentos)
        texto = json.dumps(resultado, ensure_ascii=False, indent=2)
        if args.saida:
            args.saida.parent.mkdir(parents=True, exist_ok=True)
            args.saida.write_text(texto + '\n', encoding='utf-8')
        print(texto)
    except (OSError, ValueError, KeyError, TypeError) as erro:
        parser.exit(1, f'Erro: {erro}\n')

if __name__ == '__main__':
    main()
