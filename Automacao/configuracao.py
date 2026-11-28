"""Carregamento dos perfis e resolução dos projetos por canal."""

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PERFIL_PADRAO = 'techmind_wealth'
_NOME_RESERVADO = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])(?:\..*)?', re.IGNORECASE)


def merge_config(base, override):
    result = dict(base)
    for key, value in override.items():
        result[key] = merge_config(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else value
    return result


def carregar_configuracao(perfil):
    if not isinstance(perfil, str) or not re.fullmatch(r'[a-zA-Z0-9_-]+', perfil):
        raise ValueError('Nome de perfil invalido')
    profiles = HERE / 'perfis'
    path = (profiles / f'{perfil}.json').resolve()
    if path.parent != profiles or _NOME_RESERVADO.fullmatch(path.name):
        raise ValueError('Caminho de perfil invalido')
    base = json.loads((HERE / 'config_global.json').read_text(encoding='utf-8-sig'))
    if path.is_file():
        return merge_config(base, json.loads(path.read_text(encoding='utf-8-sig')))
    if perfil == PERFIL_PADRAO:
        return base
    raise FileNotFoundError(f'Perfil nao encontrado: {path}')


def _resolver_filho(base, nome):
    if (
        not isinstance(nome, str) or not nome or nome in ('.', '..')
        or nome != nome.strip() or nome.endswith('.')
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', nome)
        or _NOME_RESERVADO.fullmatch(nome)
    ):
        raise ValueError(f'Nome de diretorio invalido: {nome!r}')
    path = (base / nome).resolve()
    if path.parent != base:
        raise ValueError(f'Caminho fora do diretorio permitido: {nome!r}')
    return path


def resolver_diretorio_canal(perfil, *, raiz=None, cfg=None):
    if cfg is None:
        cfg = carregar_configuracao(perfil)
    root = ROOT if raiz is None else Path(raiz).resolve()
    channel = _resolver_filho(root, cfg.get('canal', {}).get('diretorio', '02_Videos'))
    if not channel.is_dir():
        raise FileNotFoundError(f'Diretorio do canal nao encontrado: {channel}')
    return channel


def resolver_projeto(perfil, video, *, raiz=None, cfg=None):
    channel = resolver_diretorio_canal(perfil, raiz=raiz, cfg=cfg)
    project = _resolver_filho(channel, video)
    if not project.is_dir():
        raise FileNotFoundError(f'Projeto nao encontrado: {project}')
    manifest = project / 'manifest.json'
    if not manifest.resolve().is_relative_to(project):
        raise ValueError('Manifest fora do diretorio do projeto')
    return project
