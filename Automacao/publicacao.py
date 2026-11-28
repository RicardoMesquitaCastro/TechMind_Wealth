import re
from pathlib import Path


def obter_publicacao(manifest):
    dados = manifest.get("publicacao")

    if not isinstance(dados, dict):
        dados = {}

    titulo = dados.get("titulo")
    descricao = dados.get("descricao")
    hashtags = dados.get("hashtags")

    return {
        "titulo": titulo.strip() if isinstance(titulo, str) else "",
        "descricao": descricao.strip() if isinstance(descricao, str) else "",
        "hashtags": hashtags if isinstance(hashtags, list) else []
    }


def sanitizar_titulo(titulo):
    if not isinstance(titulo, str):
        return ""

    titulo = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", titulo)
    titulo = re.sub(r"\s+", " ", titulo).strip(" .")
    titulo = titulo[:120].rstrip(" .")

    reservados = {"CON", "PRN", "AUX", "NUL"}
    reservados.update(f"COM{i}" for i in range(1, 10))
    reservados.update(f"LPT{i}" for i in range(1, 10))

    if titulo.split(".")[0].upper() in reservados:
        titulo = "_" + titulo

    return titulo


def resolver_nome_final(dest, manifest, original, *, proteger_original=False):
    publicacao = obter_publicacao(manifest)
    titulo = sanitizar_titulo(publicacao["titulo"])

    if not titulo:
        if not proteger_original:
            return original
        titulo = Path(original).stem

    dest = Path(dest)
    candidato = dest / f"{titulo}.mp4"
    numero = 2

    while candidato.exists() or candidato.with_suffix(".json").exists():
        candidato = dest / f"{titulo} ({numero}).mp4"
        numero += 1

    return candidato
