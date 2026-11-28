"""TechMind Wealth — sugestões conservadoras de roteiro com aprovação humana.

Não utiliza API, não altera manifest.json e não interfere no motor de vídeo.
Execute --ajuda para exemplos. Compatível com o fluxo anterior --propor/--aprovar/--exportar.
"""
import argparse
import copy
import json
import re
from datetime import datetime
from pathlib import Path



def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', text.strip()) if s.strip()]


def assess(text, cfg):
    flags = []
    max_words = int(cfg.get('limite_palavras_frase', 23))
    for n, sentence in enumerate(sentences(text), 1):
        words = re.findall(r'\b[\wÀ-ÿ-]+\b', sentence, flags=re.UNICODE)
        if len(words) > max_words:
            flags.append({'frase': n, 'tipo': 'frase_longa', 'trecho': sentence,
                          'observacao': f'{len(words)} palavras; avaliar divisão sem alterar sentido'})
        if re.search(r'\b(?:' + '|'.join(ACTIVE_FORMS) + r')\s+(?:pelas|pelos)\s+[\wÀ-ÿ]+\b', sentence, re.I):
            flags.append({'frase': n, 'tipo': 'construcao_participial', 'trecho': sentence,
                          'observacao': 'Considerar construção ativa; exige conferência do sentido'})
        if re.search(r'\b(?:é|são|está|estão)\s+(?:a|o|as|os)\s+\w+', sentence, re.I):
            flags.append({'frase': n, 'tipo': 'ligacao_sintatica', 'trecho': sentence,
                          'observacao': 'Somente verificar continuidade na fala; não indica erro gramatical'})
        if sentence.endswith('?'):
            flags.append({'frase': n, 'tipo': 'interrogativa', 'trecho': sentence,
                          'observacao': 'Conferir se a intenção é realmente uma pergunta'})
    return flags


# Transformações explicitamente limitadas. Não são sinônimos gerados por IA.
# A regra mantém o agente, tempo verbal e significado básico, mas exige revisão humana.
ACTIVE_FORMS = {
    'exigidas': 'exigem', 'exigidos': 'exigem',
    'solicitadas': 'solicitam', 'solicitados': 'solicitam',
    'utilizadas': 'utilizam', 'utilizados': 'utilizam',
    'adotadas': 'adotam', 'adotados': 'adotam',
}


def generate_suggestions(text, cfg):
    """Retorna propostas completas para a cena; nenhuma é aplicada automaticamente."""
    proposals = []
    seen = {text.strip()}
    for idx, sentence in enumerate(sentences(text), 1):
        # Participial -> relative clause, ONLY for known plural participles + explicit plural agent.
        pattern = re.compile(r'\b(?P<part>' + '|'.join(ACTIVE_FORMS) +
                             r')\s+(?P<prep>pelas|pelos)\s+(?P<agent>[\wÀ-ÿ]+)\b', re.I)
        for match in pattern.finditer(sentence):
            # Segurança: não converter voz passiva composta ("foram utilizadas")
            # nem orações cujo verbo principal indica um evento passado.
            # A regra de presente não preservaria o tempo desses contextos.
            before = sentence[:match.start()].rstrip()
            after = sentence[match.end():].lstrip()
            preceding = re.findall(r'[\wÀ-ÿ]+', before.lower())
            if preceding and preceding[-1] in {
                'foi', 'foram', 'era', 'eram', 'será', 'serão',
                'seria', 'seriam', 'tinha', 'tinham', 'havia', 'haviam',
            }:
                continue
            # Se a oração principal está no passado, a relação temporal do
            # particípio é ambígua: sinalizar para revisão, sem sugerir presente.
            next_word = re.match(r'([\wÀ-ÿ]+)', after.lower())
            if next_word and (
                next_word.group(1) in {
                    'foi', 'foram', 'era', 'eram', 'mudou', 'mudaram',
                    'enviou', 'enviaram', 'fez', 'fizeram', 'teve', 'tiveram',
                    'estava', 'estavam', 'havia', 'haviam',
                }
                or re.search(r'(?:aram|eram|iram|ou|eu|iu)$', next_word.group(1))
            ):
                continue
            agent = match.group('agent')
            # Conservative: avoid extending beyond a single agent word; no other grammar edits.
            verb = ACTIVE_FORMS[match.group('part').lower()]
            replacement = f'que {"as" if match.group("prep").lower() == "pelas" else "os"} {agent} {verb}'
            candidate_sentence = sentence[:match.start()] + replacement + sentence[match.end():]
            candidate = text.replace(sentence, candidate_sentence, 1)
            if candidate not in seen:
                seen.add(candidate)
                proposals.append({'id': len(proposals) + 1, 'regra': 'participio_para_ativa',
                                  'frase': idx, 'original_trecho': match.group(0),
                                  'novo_trecho': replacement, 'texto_completo': candidate,
                                  'aviso': 'Revisar concordância, sentido e fluidez antes de aprovar'})
        # Optional stylistic variant: remove initial conjunction only when full sentence begins with E.
        if re.match(r'^E\s+[A-ZÀ-Ý]', sentence):
            candidate_sentence = sentence[2:]
            candidate = text.replace(sentence, candidate_sentence, 1)
            if candidate not in seen:
                seen.add(candidate)
                proposals.append({'id': len(proposals) + 1, 'regra': 'conjuncao_inicial_opcional',
                                  'frase': idx, 'original_trecho': sentence,
                                  'novo_trecho': candidate_sentence, 'texto_completo': candidate,
                                  'aviso': 'Remover E pode alterar a conexão discursiva; aprovação necessária'})
    return proposals[:int(cfg.get('maximo_sugestoes_por_cena', 12))]



def analisar_reformulacao(original, proposta):
    """Triagem conservadora; NÃO certifica equivalência semântica."""
    def tokens(value):
        return re.findall(r"[\wÀ-ÿ]+", value.casefold())

    a, b = tokens(original), tokens(proposta)
    if not proposta.strip() or original.strip() == proposta.strip():
        return {'status': 'sem_alteracao', 'alertas': [], 'aprovacao_humana': True}
    alertas = []
    negacoes = {'não', 'nunca', 'jamais', 'nenhum', 'nenhuma', 'sem'}
    if set(a) & negacoes != set(b) & negacoes:
        alertas.append('negacao_alterada')
    numeros = lambda value: re.findall(r'\b\d+(?:[.,]\d+)?%?\b', value)
    if numeros(original) != numeros(proposta):
        alertas.append('numeros_alterados')
    if original.strip().endswith('?') != proposta.strip().endswith('?'):
        alertas.append('modalidade_interrogativa_alterada')
    marcadores_tempo = {'ontem', 'hoje', 'amanhã', 'antes', 'depois', 'agora',
                        'foi', 'foram', 'era', 'eram', 'será', 'serão',
                        'estava', 'estavam', 'passou', 'passaram'}
    if set(a) & marcadores_tempo != set(b) & marcadores_tempo:
        alertas.append('referencia_temporal_possivelmente_alterada')
    # A mudança de palavras de conteúdo é apenas um indicador de revisão.
    # Uma paráfrase legítima pode trocar palavras sem alterar o significado.
    if len(set(a) ^ set(b)) >= 4:
        alertas.append('vocabulario_substancialmente_alterado')
    if len(b) > len(a) * 1.5 or len(a) > len(b) * 1.5:
        alertas.append('comprimento_muito_diferente')
    return {'status': 'revisao_humana_obrigatoria', 'alertas': alertas,
            'aprovacao_humana': True}


def main():
    from configuracao import PERFIL_PADRAO, carregar_configuracao, resolver_projeto

    p = argparse.ArgumentParser(description='Otimizador de roteiro: sugestões e aprovação humana; sem IA externa.')
    p.add_argument('--video', default='V001_3_Tecnologias_Trabalho')
    p.add_argument('--perfil', default=PERFIL_PADRAO)
    p.add_argument('--sugerir', action='store_true', help='Gerar relatório JSON e listar alternativas automáticas')
    p.add_argument('--selecionar', type=int, metavar='CENA', help='Registrar sugestão automática de uma cena')
    p.add_argument('--opcao', type=int, metavar='N', help='Número da sugestão para --selecionar')
    p.add_argument('--propor', type=int, metavar='CENA', help='Registrar proposta manual completa para uma cena')
    p.add_argument('--texto', help='Narração completa da cena para --propor')
    p.add_argument('--aprovar', type=int, metavar='CENA', help='Aprovar proposta registrada')
    p.add_argument('--exportar', action='store_true', help='Exportar manifest_otimizado.json sem alterar original')
    args = p.parse_args()
    if not re.fullmatch(r'[\w-]+', args.video):
        p.error('Nome de vídeo inválido')
    try:
        global_cfg = carregar_configuracao(args.perfil)
        project = resolver_projeto(args.perfil, args.video, cfg=global_cfg)
    except (ValueError, FileNotFoundError) as exc:
        p.error(str(exc))
    manifest_path = project / 'manifest.json'
    if not manifest_path.is_file():
        p.error(f'Manifest não encontrado: {manifest_path}')
    manifest = read_json(manifest_path)
    cfg = global_cfg.get('otimizacao_roteiro', {})
    language = global_cfg.get('audio', {}).get('idioma', 'pt-BR')
    scenes = manifest.get('cenas', [])
    report_path = project / '_temporarios' / 'revisao_roteiro.json'
    report = read_json(report_path) if report_path.exists() else {'versao': 2, 'cenas': {}}
    report.setdefault('cenas', {})

    def original_at(n):
        if not 1 <= n <= len(scenes):
            p.error('Número da cena inválido')
        return scenes[n-1].get('narracao', {}).get(language, '')

    if args.propor is not None or args.selecionar is not None:
        n = args.propor if args.propor is not None else args.selecionar
        original = original_at(n)
        if args.propor is not None:
            if not args.texto or not args.texto.strip():
                p.error('--propor requer --texto com a narração completa')
            proposed = args.texto.strip()
            source = 'manual'
        else:
            if args.opcao is None:
                p.error('--selecionar requer --opcao N; veja opções com --sugerir')
            options = generate_suggestions(original, cfg)
            match = next((s for s in options if s['id'] == args.opcao), None)
            if match is None:
                p.error('Opção não encontrada. Execute --sugerir novamente')
            proposed = match['texto_completo']
            source = match['regra']
        if proposed == original:
            p.error('Proposta idêntica ao original')
        triagem = analisar_reformulacao(original, proposed)
        report['cenas'][str(n)] = {'original': original, 'proposta': proposed,
                                   'triagem': triagem,
                                   'origem': source, 'aprovada': False,
                                   'registrada_em': datetime.now().isoformat(timespec='seconds')}
        save_json(report_path, report)
        print(f'Cena {n}: proposta registrada, NÃO aprovada. Relatório: {report_path}')
        print('Proposta completa:', proposed)
        print('Triagem:', json.dumps(triagem, ensure_ascii=False))
        return

    if args.aprovar is not None:
        original = original_at(args.aprovar)
        entry = report['cenas'].get(str(args.aprovar))
        if not entry:
            p.error('Sem proposta para a cena; use --selecionar ou --propor')
        if entry.get('original') != original:
            p.error('Manifest mudou desde a proposta. Gere uma nova proposta')
        print('ATENÇÃO: a aprovação confirma sua revisão de sentido, tempo verbal e termos técnicos.')
        entry['aprovada'] = True
        entry['aprovada_em'] = datetime.now().isoformat(timespec='seconds')
        save_json(report_path, report)
        print(f'Cena {args.aprovar} aprovada; manifest.json permanece intacto')
        return

    if args.exportar:
        output = copy.deepcopy(manifest)
        applied = []
        for key, entry in report['cenas'].items():
            try:
                n = int(key)
            except ValueError:
                continue
            if not entry.get('aprovada'):
                continue
            original = original_at(n)
            if entry.get('original') != original:
                p.error(f'Cena {n}: texto original mudou; exportação cancelada')
            output['cenas'][n-1]['narracao'][language] = entry['proposta']
            applied.append(n)
        if not applied:
            print('Nenhuma proposta aprovada. Exportação não realizada.')
            return
        dest = project / 'manifest_otimizado.json'
        save_json(dest, output)
        print(f'Exportado: {dest} | cenas aprovadas: {sorted(applied)}')
        print('ATENÇÃO: motor_video.py continua lendo manifest.json; nenhuma narração foi alterada.')
        return

    result = {'versao': 2, 'video': args.video, 'idioma': language, 'cenas': []}
    for n, scene in enumerate(scenes, 1):
        original = scene.get('narracao', {}).get(language, '')
        flags = assess(original, cfg)
        options = generate_suggestions(original, cfg) if cfg.get('gerar_sugestoes_automaticas', True) else []
        for option in options:
            option['triagem'] = analisar_reformulacao(original, option['texto_completo'])
        result['cenas'].append({'numero': n, 'texto_original': original,
                               'observacoes': flags, 'sugestoes': options})
        print(f'\nCENA {n} | {len(flags)} observação(ões) | {len(options)} sugestão(ões)')
        for flag in flags:
            print(f'  ! {flag["tipo"]}: {flag["trecho"]}')
        for option in options:
            print(f'  [{option["id"]}] {option["regra"]}: {option["texto_completo"]}')
            print(f'      {option["aviso"]}')
    if args.sugerir:
        dest = project / '_temporarios' / 'sugestoes_roteiro.json'
        save_json(dest, result)
        print(f'\nRelatório de sugestões: {dest}')
    print('\nNenhum texto modificado. Para escolher: --selecionar CENA --opcao N; depois --aprovar CENA e --exportar.')


if __name__ == '__main__':
    main()
