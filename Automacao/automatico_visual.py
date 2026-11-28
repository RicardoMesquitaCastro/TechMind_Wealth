"""Pesquisa e download visual com retomada, mantendo revisao editorial separada."""
import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from PIL import Image, ImageOps

from compatibilidade_visual import CompatibilidadeVisual, triagem_metadados
from configuracao import carregar_configuracao, resolver_projeto
from persistencia_visual import BloqueioOcupado, ProgressoVisual, bloqueio, rejeicao, assinaturas
from pixabay_visual import buscar
from plano_visual import plano
from rede_visual import OrcamentoEsgotado, PausaProvedor, RedeVisual, VarianteIndisponivel, politica_coleta


def preparar_imagem(im, mw, mh, min_w=800, min_h=1280):
    """Amplia proporcionalmente, sem recortar nem deformar."""
    w, h = im.size
    if h <= w or w < min(min_w, mw) or h < min(min_h, mh):
        raise ValueError(f'Resolu\u00e7\u00e3o recebida insuficiente: {w}x{h}')
    escala = max(1.0, mw / w, mh / h)
    if escala > 1:
        im = im.resize((math.ceil(w * escala), math.ceil(h * escala)),
                       Image.Resampling.LANCZOS)
    return im, escala


def _baixar(url, limite):
    with urlopen(Request(url, headers={"User-Agent": "TechMind-Wealth/1.0"}), timeout=30) as resposta:
        return resposta.read(limite + 1)


def _opcoes(foto):
    for campo in ("imageURL", "largeImageURL"):
        url = foto.get(campo)
        if not url:
            continue
        partes = urlsplit(url)
        host = partes.hostname or ""
        if partes.scheme == "https" and not partes.username and not partes.password and (
            host == "pixabay.com" or host.endswith(".pixabay.com")
        ):
            url_sem_segredos = urlunsplit((partes.scheme, host, "", "", ""))
            # A chave distingue derivados, omite credenciais da query e nao guarda a URL completa.
            yield url, {"campo": campo, "url": url_sem_segredos,
                        "assinatura": hashlib.sha256(url.encode()).hexdigest()}


def _orcamento_downloads(args, regra):
    if not getattr(args, "completo", False):
        return args.limite_downloads
    limite = regra["max_tentativas_completo"]
    if type(limite) is not int or limite <= 0:
        raise ValueError("max_tentativas_completo deve ser inteiro positivo")
    return limite


def _coletar(a, cfg, chave, root, video, banco, out):
    manifest = json.loads((video / "manifest.json").read_text(encoding="utf-8-sig"))
    ajustes = manifest.get("musical", {})
    settings = {**cfg.get("musical", {}), **ajustes}
    settings = {**settings, **settings.get("ajustes_por_video", {}).get(manifest.get("video", a.video), {}), **ajustes}
    items, grupos = plano(manifest, settings)
    pastas = {item["pasta"] for item in items}
    if len(items) != len(pastas) or any(
        not pasta or pasta in (".", "..") or not all(c.isalnum() or c in "_-" for c in pasta)
        for pasta in pastas
    ):
        raise ValueError("Pastas invalidas ou repetidas no plano")

    regra = politica_coleta(cfg, "pixabay")
    orcamento = _orcamento_downloads(a, regra)
    rede = RedeVisual(banco / ".rede_visual", "pixabay", regra)
    resolucao = cfg.get("identidade_visual", {}).get(
        "resolucao_preferencial", {"largura": 1080, "altura": 1920}
    )
    mw, mh = resolucao["largura"], resolucao["altura"]
    tema = cfg.get("compatibilidade_visual", {})
    clip = {}
    if tema.get("clip"):
        clip = json.loads((root / "Automacao" / "config_imagens.json").read_text(encoding="utf-8"))
        clip["negativos"] = [*clip["negativos"], *tema.get("negativos_clip", [])]
    compat = CompatibilidadeVisual(tema, clip)
    resultados = {}
    tentativas = 0
    limite = 30 * 1024 * 1024
    assinatura_clip = {
        k: clip[k] for k in ("modelo", "similaridade_minima", "similaridade_essencial", "margem_negativa", "negativos")
    } if clip else {}
    por_pasta = {item["pasta"]: item for item in items}
    criterios_por_pasta = {
        pasta: {
            "versao": 2, "perfil": a.perfil, "consulta": cena.get("pesquisa_imagem"),
            "contexto": cena.get("contexto_publicacao", {}), "alvo": [mw, mh],
            "minimo": [a.min_largura, a.min_altura], "max_bytes": limite,
            "tema": tema, "clip": assinatura_clip,
        } for pasta, cena in por_pasta.items()
    }

    def reavaliar(registro, caminho, criterios):
        esperado = assinaturas(criterios)
        anterior = registro.get("assinaturas", {})
        if anterior.get("tecnica") != esperado["tecnica"]:
            recebida = registro.get("largura_recebida"), registro.get("altura_recebida")
            tamanho = registro.get("bytes_recebidos")
            if not all(type(x) is int and x > 0 for x in (*recebida, tamanho)) or not registro.get("sha256_original"):
                return None, "evidencia_tecnica_original_insuficiente"
            w, h = recebida
            if (h <= w or w < min(a.min_largura, mw) or h < min(a.min_altura, mh)
                    or tamanho > limite or registro["largura"] < mw or registro["altura"] < mh):
                return None, "criterios_tecnicos_nao_atendidos"
        cena = por_pasta[registro["pasta"]]
        semantica = registro.get("validacao_semantica", {"estado": "nao_realizada"})
        triagem = registro.get("triagem_metadados", {})
        if anterior.get("tematica") != esperado["tematica"]:
            triagem = triagem_metadados(registro.get("metadados_tema", {}), cena, tema)
            if cena.get("pesquisa_imagem"):
                with Image.open(caminho) as imagem_existente:
                    semantica = compat.avaliar(imagem_existente, cena)
                if tema.get("clip") and semantica["estado"] == "nao_realizada":
                    return None, "revalidacao_semantica_indisponivel"
        return {**registro, "validacao_tecnica": "aprovada",
                "triagem_metadados": triagem, "validacao_semantica": semantica,
                "aprovacao_editorial": "pendente", "liberado_producao": False}, "revalidado_localmente"

    progresso = ProgressoVisual(out, pastas, banco)
    avisos = progresso.reconciliar(criterios_por_pasta, reavaliar)
    if avisos:
        print(f"Reconciliacao: {len(avisos)} ocorrencia(s) em reconciliacao.json.")
    usados = {registro["id"] for registro in progresso.validos.values()}
    hashes = {registro["sha256_original"] for registro in progresso.validos.values()
              if registro.get("sha256_original")}

    def reservar():
        nonlocal tentativas
        if tentativas >= orcamento:
            raise OrcamentoEsgotado()
        tentativas += 1

    try:
        for indice in (indice for grupo in grupos for indice in grupo):
            cena = items[indice]
            pasta, consulta = cena["pasta"], cena.get("pesquisa_imagem")
            if not consulta or pasta in progresso.validos:
                continue
            if tentativas >= orcamento:
                break
            if consulta not in resultados:
                resultados[consulta] = buscar(
                    chave, consulta, 20, banco / ".cache_pixabay_pesquisa", rede=rede
                )["hits"]
            candidatos = [
                (f, triagem_metadados(f, cena, tema)) for f in resultados[consulta]
                if f["imageWidth"] >= mw and f["imageHeight"] >= mh and f["imageHeight"] > f["imageWidth"]
            ]
            candidatos.sort(key=lambda par: (
                len(par[1]["sinais"]), -len(par[1]["positivos"]),
                abs(par[0]["imageWidth"] / par[0]["imageHeight"] - 9 / 16), -par[0].get("likes", 0)
            ))
            criterios = criterios_por_pasta[pasta]
            for foto, triagem in candidatos:
                identificador = foto["id"]
                if identificador in usados:
                    continue
                for url, variante in _opcoes(foto):
                    agora = rede.agora()
                    if (progresso.ja_rejeitado("pixabay", identificador, variante, criterios, hashes)
                            or progresso.variante_indisponivel("pixabay", identificador, variante, agora)):
                        continue
                    try:
                        dados = rede.executar(
                            "download", lambda: _baixar(url, limite), reservar,
                            disponivel=lambda: tentativas < orcamento,
                        )
                    except VarianteIndisponivel as erro:
                        progresso.registrar_indisponibilidade(
                            "pixabay", identificador, variante, erro.codigo, rede.agora(),
                            regra["indisponibilidade_variante_segundos"],
                        )
                        print(str(erro))
                        continue
                    digest = hashlib.sha256(dados).hexdigest()
                    motivo = None
                    recebido = None
                    if len(dados) > limite:
                        motivo = "arquivo_excede_limite"
                    elif digest in hashes:
                        motivo = "duplicado_no_projeto"
                    else:
                        try:
                            with Image.open(io.BytesIO(dados)) as original:
                                original.load()
                                imagem = ImageOps.exif_transpose(original).convert("RGB")
                            recebido = imagem.size
                        except (OSError, ValueError, Image.DecompressionBombError):
                            motivo = "imagem_invalida"
                        if motivo is None:
                            try:
                                imagem, escala = preparar_imagem(imagem, mw, mh, a.min_largura, a.min_altura)
                            except ValueError:
                                motivo = "resolucao_ou_orientacao_insuficiente"
                        if motivo is None:
                            semantica = compat.avaliar(imagem, cena)
                            # Similaridade e sinal auxiliar; nunca veto automatico nesta versao.
                    if motivo:
                        rejeitada = rejeicao("pixabay", identificador, variante, motivo, criterios, recebido)
                        if motivo == "duplicado_no_projeto":
                            rejeitada["duplicado_sha256"] = digest
                        progresso.registrar_rejeicao(rejeitada)
                        print(f"Pixabay {identificador}: {motivo}.")
                        continue
                    progresso.salvar(pasta, imagem, {
                        "id": identificador, "provedor": "pixabay", "consulta": consulta,
                        "variante": variante, "criterios": criterios, "bytes_recebidos": len(dados),
                        "metadados_tema": {k: foto.get(k) for k in ("tags", "title", "alt")},
                        "largura": imagem.width, "altura": imagem.height,
                        "largura_recebida": recebido[0], "altura_recebida": recebido[1],
                        "ampliada": escala > 1, "fator_ampliacao": escala, "autor": foto.get("user"),
                        "pagina": foto.get("pageURL"), "sha256": digest, "sha256_original": digest,
                        "licenca_url": "https://pixabay.com/service/license-summary/",
                        "validacao_tecnica": "aprovada", "triagem_metadados": triagem,
                        "validacao_semantica": semantica, "aprovacao_editorial": "pendente",
                        "licenca": "pendente", "status": "pendente_revisao_visual_e_licenca",
                        "liberado_producao": False,
                    })
                    hashes.add(digest)
                    usados.add(identificador)
                    print(f"{pasta}: Pixabay {identificador}; semantica: {semantica['estado']}.", flush=True)
                    break
                if pasta in progresso.validos:
                    break
    except OrcamentoEsgotado:
        print("Limite de tentativas de download atingido. Estado preservado.")
    print(f"Tentativas nesta execucao: {tentativas}; imagens validas acumuladas: {len(progresso.validos)}/{len(items)}")
    print("Pasta de teste:", out)
    pendentes = [cena["pasta"] for cena in items if cena["pasta"] not in progresso.validos]
    if not pendentes:
        print("Status da coleta: completa")
        return 0
    if not getattr(a, "completo", False):
        print("Status da coleta: lote limitado concluido; itens pendentes:", len(pendentes))
        return 0
    print("Itens pendentes:", ", ".join(pendentes))
    if tentativas >= orcamento:
        print("Status da coleta: incompleta; orcamento esgotado")
        return 3
    print("Status da coleta: incompleta; candidatos insuficientes")
    return 2


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--perfil", required=True)
    p.add_argument("--video", required=True)
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--limite-downloads", type=int, default=3, choices=range(1, 20))
    modo.add_argument("--completo", action="store_true",
                      help="Tenta completar o plano nesta execucao, com orcamento configurado")
    p.add_argument("--min-largura", type=int, default=800)
    p.add_argument("--min-altura", type=int, default=1280)
    a = p.parse_args()
    if a.min_largura < 800 or a.min_altura < 1280:
        p.error("Resolucao alternativa minima: 800x1280")
    if any(not x or not all(c.isalnum() or c in "_-" for c in x) for x in (a.perfil, a.video)):
        p.error("Perfil ou video invalido")
    chave = os.getenv("PIXABAY_API_KEY", "").strip()
    if not chave:
        p.error("PIXABAY_API_KEY ausente")
    root = Path(__file__).resolve().parent.parent
    try:
        cfg = carregar_configuracao(a.perfil)
        video = resolver_projeto(a.perfil, a.video, cfg=cfg)
        banco = root / "Banco_Visual"
        out = banco / a.perfil / "teste_automatico" / a.video
        with bloqueio(out / ".coleta.lock"):
            codigo = _coletar(a, cfg, chave, root, video, banco, out)
        if codigo:
            p.exit(codigo)
    except (BloqueioOcupado, PausaProvedor, RuntimeError, ValueError) as erro:
        mensagem = str(erro).replace(chave, "[credencial omitida]")
        p.exit(1, f"Status da coleta: falha. {mensagem}\n")
    except (OSError, KeyError, TypeError) as erro:
        p.exit(1, f"Status da coleta: falha. {type(erro).__name__}.\n")


if __name__ == "__main__":
    main()
