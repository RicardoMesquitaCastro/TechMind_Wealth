"""Triagem por metadados e CLIP estritamente local."""
import re
import unicodedata
from pathlib import Path


def _normalizar(texto):
    return re.sub(r"[^\w]+", " ", unicodedata.normalize("NFC", texto).casefold()).strip()


def _correspondencias(texto, expressoes):
    texto = f" {_normalizar(texto)} "
    return [termo for termo in expressoes if _normalizar(termo) and f" {_normalizar(termo)} " in texto]


def triagem_metadados(candidato, cena, regras):
    campos = " ".join(str(candidato.get(k) or "") for k in ("tags", "title", "alt"))
    positivos = _correspondencias(campos, regras.get("priorizar", []))
    negativos = _correspondencias(campos, regras.get("sinalizar", []))
    autorizados = set(_correspondencias(cena.get("pesquisa_imagem", ""), negativos))
    return {
        "positivos": positivos,
        "sinais": [termo for termo in negativos if termo not in autorizados],
        "metodo": "metadados",
    }


class CompatibilidadeVisual:
    def __init__(self, regras, parametros_clip, carregar=None):
        self.regras = regras
        self.parametros = parametros_clip
        self.carregar = carregar or self._carregar_local
        self.modelo = None
        self.estado = "desativada" if not regras.get("clip", False) else "pendente"

    def _carregar_local(self):
        from huggingface_hub import snapshot_download
        from validador_visual import ValidadorVisual

        identificador = self.parametros["modelo"]
        diretorio = Path(identificador)
        if not diretorio.is_dir():
            diretorio = Path(snapshot_download(identificador, local_files_only=True))
        if not (diretorio / "config.json").is_file() or not (
            (diretorio / "model.safetensors").is_file() or (diretorio / "pytorch_model.bin").is_file()
        ):
            raise FileNotFoundError("Pesos/configuracao CLIP incompletos no cache local")
        return ValidadorVisual({**self.parametros, "modelo": str(diretorio.resolve())})

    def avaliar(self, imagem, cena, *, incluir_contexto=True):
        if self.estado == "pendente":
            try:
                self.modelo = self.carregar()
            except Exception as erro:
                self.estado = "indisponivel"
                self.motivo = type(erro).__name__
            else:
                self.estado = "disponivel"
        if self.modelo is None:
            return {"estado": "nao_realizada", "motivo": getattr(self, "motivo", self.estado)}
        contexto = cena.get("contexto_publicacao", {})
        consulta = cena["pesquisa_imagem"]
        trechos = [consulta, contexto.get("titulo", "")[:80], contexto.get("descricao", "")[:120]]
        prompt = ". ".join(t for t in trechos if t) if incluir_contexto else consulta
        tokenizer = self.modelo.processor.tokenizer
        quantidade_tokens = len(tokenizer.encode(prompt, truncation=False))
        max_tokens = self.modelo.model.config.text_config.max_position_embeddings
        try:
            resultado = self.modelo.avaliar(imagem, prompt, (consulta,))
        except Exception as erro:
            return {"estado": "nao_realizada", "motivo": type(erro).__name__}
        return {"estado": "compativel" if resultado["aprovada"] else "incompativel",
                "similaridade": resultado["similaridade"], "essencial": resultado["essencial"],
                "negativo_maximo": resultado["negativo_maximo"], "tokens": quantidade_tokens,
                "limite_tokens": max_tokens, "truncado": quantidade_tokens > max_tokens}
