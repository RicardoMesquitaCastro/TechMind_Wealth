import re
import unicodedata


def destacar_divindades(
    texto,
    settings,
    escapar,
    exclusoes=()
):
    if not settings.get("destaque_divino", False):
        return escapar(texto)

    texto = unicodedata.normalize("NFC", texto)

    termos = settings.get("termos_divinos", [])

    termos = sorted(
        {
            unicodedata.normalize("NFC", t.strip())
            for t in termos
            if isinstance(t, str) and t.strip()
        },
        key=len,
        reverse=True
    )

    if not termos:
        return escapar(texto)

    def expressao(termo):
        partes = re.split(r"\s+", termo)
        return r"\s+".join(
            re.escape(p) for p in partes
        )

    pattern = re.compile(
        r"(?<!\w)(?:"
        + "|".join(expressao(t) for t in termos)
        + r")(?!\w)"
    )

    bloqueios = []

    for item in exclusoes or ():
        if not isinstance(item, str) or not item:
            continue

        item = unicodedata.normalize("NFC", item)

        for match in re.finditer(
            re.escape(item),
            texto
        ):
            bloqueios.append(match.span())

    def cor_ass(rgb):
        rgb = rgb.lstrip("#")

        if not re.fullmatch(r"[0-9a-fA-F]{6}", rgb):
            raise ValueError("Cor ASS invalida")

        return (
            "&H"
            + rgb[4:6]
            + rgb[2:4]
            + rgb[0:2]
            + "&"
        )

    dourado = cor_ass(
        settings.get("cor_dourada", "#D4AF37")
    )

    branco = cor_ass(
        settings.get("cor_texto", "#FFFFFF")
    )

    resultado = []
    anterior = 0

    for match in pattern.finditer(texto):
        inicio, fim = match.span()

        if any(
            inicio < b and fim > a
            for a, b in bloqueios
        ):
            continue

        resultado.append(
            escapar(texto[anterior:inicio])
        )

        resultado.append(
            r"{\1c" + dourado + "}"
            + escapar(match.group())
            + r"{\1c" + branco + "}"
        )

        anterior = fim

    resultado.append(escapar(texto[anterior:]))

    return "".join(resultado)
