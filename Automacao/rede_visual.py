"""Controle persistente de acesso a provedores de imagens."""
import math
import time
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError

from configuracao import merge_config
from persistencia_visual import BloqueioOcupado, bloqueio, gravar_json, ler_json


class OrcamentoEsgotado(Exception):
    """Limite de tentativas de download da invocacao atingido."""


class VarianteIndisponivel(RuntimeError):
    def __init__(self, codigo):
        self.codigo = codigo
        super().__init__(f"HTTP {codigo} em download")


class PausaProvedor(Exception):
    """Operacao interrompida com o prazo do provedor preservado."""

    def __init__(self, liberar_em):
        super().__init__(f"HTTP 429: provedor suspenso ate o instante UTC {liberar_em:.0f}")
        self.liberar_em = liberar_em


def politica_coleta(config, provedor):
    global_visual = config["coleta_visual"]
    regra = merge_config(global_visual, global_visual.get("provedores", {}).get(provedor, {}))
    for chave in ("intervalo_requisicoes_segundos", "pausa_429_segundos", "cache_pesquisa_segundos", "indisponibilidade_variante_segundos"):
        valor = regra[chave]
        if type(valor) not in (int, float) or not math.isfinite(valor) or valor <= 0:
            raise ValueError(f"Parametro invalido: {chave}")
    tentativas = regra["max_retentativas_429"]
    if type(tentativas) is not int or not 0 <= tentativas <= 2:
        raise ValueError("max_retentativas_429 deve estar entre 0 e 2")
    if type(regra["retomada_automatica"]) is not bool:
        raise ValueError("retomada_automatica deve ser booleana")
    return regra


def espera_retry_after(valor, agora, padrao):
    if not valor:
        return padrao
    try:
        segundos = float(int(valor)) if valor.strip().isascii() and valor.strip().isdigit() else (
            parsedate_to_datetime(valor).timestamp() - agora
        )
    except (TypeError, ValueError, OverflowError):
        return padrao
    return max(padrao, segundos)


class RedeVisual:
    def __init__(self, pasta, provedor, regra, agora=time.time, dormir=time.sleep):
        if not provedor.isascii() or not provedor.isalnum():
            raise ValueError("Provedor invalido")
        self.estado = pasta / f"{provedor}.json"
        self.trava = pasta / f"{provedor}.lock"
        self.regra = regra
        self.agora = agora
        self.dormir = dormir

    def executar(self, operacao, chamar, reservar=None, disponivel=None):
        if operacao not in ("pesquisa", "download"):
            raise ValueError("Tipo de operacao invalido")
        repeticoes = 0
        while True:
            try:
                with bloqueio(self.trava):
                    estado = ler_json(self.estado, {})
                    agora = self.agora()
                    liberar = estado.get("liberar_em", 0)
                    espera = max(liberar, estado.get("proxima_em", 0)) - agora
                    if liberar > agora and not self.regra["retomada_automatica"]:
                        raise PausaProvedor(liberar)
                    if espera <= 0:
                        if reservar is not None:
                            reservar()
                        estado["proxima_em"] = agora + self.regra["intervalo_requisicoes_segundos"]
                        contagens = estado.setdefault("requisicoes", {})
                        contagens[operacao] = contagens.get(operacao, 0) + 1
                        gravar_json(self.estado, estado)
                        try:
                            return chamar()
                        except HTTPError as erro:
                            codigo = erro.code
                            cabecalho = erro.headers.get("Retry-After") if erro.headers else None
                            erro.close()
                            if operacao == "download" and codigo in (404, 410):
                                raise VarianteIndisponivel(codigo) from None
                            if codigo != 429:
                                # HTTPError original inclui a URL, que pode conter uma chave.
                                raise RuntimeError(f"HTTP {erro.code} em {operacao}") from None
                            agora = self.agora()
                            prazo = agora + espera_retry_after(cabecalho, agora, self.regra["pausa_429_segundos"])
                            estado["liberar_em"] = prazo
                            gravar_json(self.estado, estado)
                            if (not self.regra["retomada_automatica"]
                                    or repeticoes >= self.regra["max_retentativas_429"]):
                                raise PausaProvedor(prazo) from None
                            repeticoes += 1
                            espera = max(estado["proxima_em"], prazo) - agora
                            print(f"HTTP 429 em {operacao}: espera de {espera:.0f}s antes da nova tentativa.", flush=True)
                        except (URLError, TimeoutError, OSError):
                            raise RuntimeError(f"Falha de transporte em {operacao}") from None
            except BloqueioOcupado:
                espera = 0.25
            if disponivel is not None and not disponivel():
                raise OrcamentoEsgotado()
            self.dormir(espera)
