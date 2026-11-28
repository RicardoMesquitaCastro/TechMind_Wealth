"""Persistencia de coleta visual, com trava por projeto e diario de publicacao."""
import errno
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image


CHAVES_TECNICAS = ('versao', 'alvo', 'minimo', 'max_bytes')
MOTIVOS_TECNICOS = {'arquivo_excede_limite', 'imagem_invalida', 'resolucao_ou_orientacao_insuficiente'}


class BloqueioOcupado(RuntimeError):
    pass


@contextmanager
def bloqueio(caminho):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("a+b") as arquivo:
        arquivo.seek(0)
        if os.name == "nt":
            import msvcrt

            if os.fstat(arquivo.fileno()).st_size == 0:
                arquivo.write(b"\0")
                arquivo.flush()
            arquivo.seek(0)
            travar = lambda: msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
            liberar = lambda: msvcrt.locking(arquivo.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            travar = lambda: fcntl.flock(arquivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
            liberar = lambda: fcntl.flock(arquivo, fcntl.LOCK_UN)
        try:
            travar()
        except OSError as erro:
            if erro.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            raise BloqueioOcupado(f"Coleta em uso: {caminho.name}") from None
        try:
            yield
        finally:
            arquivo.seek(0)
            liberar()


def ler_json(caminho, padrao):
    if caminho.exists():
        return json.loads(caminho.read_text(encoding="utf-8-sig"))
    return padrao


def gravar_json(caminho, valor):
    dados = (json.dumps(valor, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=caminho.parent, prefix=".visual_", delete=False) as arquivo:
        temporario = Path(arquivo.name)
    try:
        with temporario.open("wb") as arquivo:
            arquivo.write(dados)
            arquivo.flush()
            os.fsync(arquivo.fileno())
        if temporario.read_bytes() != dados:
            raise OSError("Falha de integridade ao salvar progresso visual")
        temporario.replace(caminho)
    finally:
        temporario.unlink(missing_ok=True)


def sha256_arquivo(caminho):
    with caminho.open("rb") as arquivo:
        return hashlib.file_digest(arquivo, "sha256").hexdigest()


def rejeicao(provedor, identificador, variante, motivo, criterios, dimensoes=None):
    return {
        "provedor": provedor,
        "id": identificador,
        "variante": variante,
        "motivo": motivo,
        "dimensoes_recebidas": list(dimensoes) if dimensoes else None,
        "criterios": criterios,
        "data_utc": datetime.now(timezone.utc).isoformat(),
    }


def assinatura(criterios):
    canonico = json.dumps(criterios, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def assinaturas(criterios):
    tecnico = {k: criterios.get(k) for k in CHAVES_TECNICAS}
    return {"tecnica": assinatura(tecnico), "tematica": assinatura(criterios)}


class ProgressoVisual:
    def __init__(self, pasta, esperadas, banco=None):
        self.pasta = pasta.resolve()
        self.esperadas = set(esperadas)
        self.relatorio = pasta / "relatorio.json"
        self.diario = pasta / ".publicacao_pendente.json"
        self.historico = pasta / "rejeicoes.json"
        self.compartilhado = banco / ".historico_visual" / "rejeicoes_tecnicas.json" if banco else None
        self.contextos = pasta / "historico_revalidacao.json"
        self.indisponibilidades = pasta / "indisponibilidades.json"
        self.registros = ler_json(self.relatorio, [])
        self.rejeicoes = ler_json(self.historico, [])
        self.validos = {}

    def _caminho(self, registro):
        relativo = Path(registro["arquivo"])
        destino = (self.pasta / relativo).resolve()
        if (destino.parent != self.pasta / registro["pasta"]
                or not destino.is_relative_to(self.pasta)):
            raise ValueError("Caminho fora da pasta do item")
        return destino

    def _validar_jpeg(self, registro):
        caminho = self._caminho(registro)
        with Image.open(caminho) as imagem:
            largura, altura = imagem.size
            if (imagem.format != "JPEG" or altura <= largura
                    or (largura, altura) != (registro["largura"], registro["altura"])):
                raise ValueError("Formato, orientacao ou dimensoes divergentes")
            imagem.verify()
        with Image.open(caminho) as imagem:
            imagem.load()
        digest = sha256_arquivo(caminho)
        if registro.get("sha256_jpeg", digest) != digest:
            raise ValueError("Hash do JPEG divergente")
        return digest

    def reconciliar(self, criterios=None, reavaliar=None):
        self.validos = {}
        avisos = []
        atualizados = {}
        historico = ler_json(self.contextos, [])
        pendente = ler_json(self.diario, None)
        if pendente is not None:
            try:
                self._validar_jpeg(pendente)
            except (OSError, ValueError, KeyError):
                avisos.append({"arquivo": pendente.get("arquivo"), "motivo": "publicacao_interrompida"})
            else:
                self._confirmar(pendente)
            self.diario.unlink()
        referenciados = set()
        for registro in self.registros:
            if registro.get("pasta") not in self.esperadas:
                continue
            try:
                caminho = self._caminho(registro)
                referenciados.add(caminho)
                digest = self._validar_jpeg(registro)
            except (OSError, ValueError, KeyError, TypeError) as erro:
                avisos.append({"arquivo": registro.get("arquivo"), "motivo": type(erro).__name__})
                continue
            pasta_item = registro["pasta"]
            atual = {
                **registro, "sha256_jpeg": digest,
                "sha256_original": registro.get("sha256_original", registro.get("sha256")),
            }
            if criterios is not None:
                regra = criterios[pasta_item]
                novas = assinaturas(regra)
                if registro.get("assinaturas") != novas:
                    alterado, motivo = reavaliar(atual, caminho, regra)
                    if alterado is None:
                        evento = {"pasta": pasta_item, "motivo": motivo, "anterior": registro,
                                  "assinaturas_alvo": novas}
                        if evento not in historico:
                            historico.append(evento)
                        avisos.append({"arquivo": registro["arquivo"], "motivo": motivo})
                        continue
                    atual = {**alterado, "criterios": regra, "assinaturas": novas}
                    historico.append({"pasta": pasta_item, "motivo": motivo, "anterior": registro,
                                      "assinaturas_alvo": novas})
                    atualizados[pasta_item] = atual
            self.validos[pasta_item] = atual
        if criterios is not None:
            gravar_json(self.contextos, historico)
        if atualizados:
            novos = [atualizados.get(r["pasta"], r) for r in self.registros]
            gravar_json(self.relatorio, novos)
            self.registros = novos
        for pasta in self.esperadas:
            for caminho in (self.pasta / pasta).glob("*.jpg"):
                if caminho.resolve() not in referenciados:
                    avisos.append({"arquivo": caminho.relative_to(self.pasta).as_posix(), "motivo": "orfao"})
        if avisos:
            gravar_json(self.pasta / "reconciliacao.json", avisos)
        return avisos

    def _confirmar(self, registro):
        registros = [r for r in self.registros if r.get("pasta") != registro["pasta"]] + [registro]
        gravar_json(self.relatorio, registros)
        self.registros = registros
        self.validos[registro["pasta"]] = registro

    def salvar(self, pasta, imagem, registro):
        diretorio = self.pasta / pasta
        if pasta not in self.esperadas or diretorio.resolve() != diretorio:
            raise ValueError("Pasta invalida para o plano")
        diretorio.mkdir(parents=True, exist_ok=True)
        base = f"pixabay_{int(registro['id'])}"
        nome = diretorio / f"{base}.jpg"
        numero = 2
        while nome.exists():
            nome = diretorio / f"{base}_{numero}.jpg"
            numero += 1
        with tempfile.NamedTemporaryFile(dir=diretorio, prefix=".visual_", suffix=".part", delete=False) as f:
            temporario = Path(f.name)
        try:
            imagem.save(temporario, format="JPEG", quality=95)
            with temporario.open("r+b") as arquivo:
                os.fsync(arquivo.fileno())
            registro = {**registro, "pasta": pasta, "arquivo": nome.relative_to(self.pasta).as_posix(),
                        "sha256_jpeg": sha256_arquivo(temporario)}
            if "criterios" in registro:
                registro["assinaturas"] = assinaturas(registro["criterios"])
            gravar_json(self.diario, registro)
            os.link(temporario, nome)
            self._validar_jpeg(registro)
            self._confirmar(registro)
            self.diario.unlink()
        finally:
            temporario.unlink(missing_ok=True)

    def ja_rejeitado(self, provedor, identificador, variante, criterios, hashes=()):
        identidade = provedor, identificador, variante
        externos = ler_json(self.compartilhado, []) if self.compartilhado else []
        for item in [*self.rejeicoes, *externos]:
            if (item["provedor"], item["id"], item["variante"]) != identidade:
                continue
            anteriores = item["criterios"]
            if item["motivo"] == "duplicado_no_projeto":
                if item.get("duplicado_sha256") in hashes:
                    return True
            elif item["motivo"] == "incompativel_clip":
                # Nesta versao o resultado semantico historico nao veta coleta.
                continue
            elif all(anteriores.get(k) == criterios.get(k) for k in CHAVES_TECNICAS):
                return True
        return False

    def registrar_rejeicao(self, registro):
        if self.compartilhado and registro["motivo"] in MOTIVOS_TECNICOS:
            trava = self.compartilhado.with_suffix(".lock")
            # Em disputa, falha segura. Nenhuma escrita sem a trava.
            with bloqueio(trava):
                registros = ler_json(self.compartilhado, [])
                gravar_json(self.compartilhado, [*registros, registro])
        else:
            self.rejeicoes.append(registro)
            gravar_json(self.historico, self.rejeicoes)

    def variante_indisponivel(self, provedor, identificador, variante, agora):
        return any(item["provedor"] == provedor and item["id"] == identificador
                   and item["variante"] == variante and item["expira_em"] > agora
                   for item in ler_json(self.indisponibilidades, []))

    def registrar_indisponibilidade(self, provedor, identificador, variante, codigo, agora, segundos):
        atuais = [x for x in ler_json(self.indisponibilidades, []) if x["expira_em"] > agora]
        atuais.append({"provedor": provedor, "id": identificador, "variante": variante,
                       "status_http": codigo, "expira_em": agora + segundos})
        gravar_json(self.indisponibilidades, atuais)
