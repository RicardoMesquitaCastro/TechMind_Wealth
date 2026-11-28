import subprocess
from pathlib import Path


def gerar_capa(video, cfg):
    settings = cfg.get("capa", {})
    if not settings.get("ativada", False):
        return None

    video = Path(video)
    segundos = float(settings.get("tempo_segundos", 0.5))

    if segundos < 0:
        raise ValueError("Tempo da capa deve ser positivo ou zero.")

    destino = video.parent / "capa.jpg"
    temporario = video.parent / "capa_temporaria.jpg"

    try:
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-y", "-ss", str(segundos),
            "-i", str(video),
            "-map", "0:v:0",
            "-frames:v", "1",
            "-q:v", "2",
            str(temporario)
        ], check=True)

        if not temporario.is_file() or temporario.stat().st_size == 0:
            raise RuntimeError("Nenhum quadro extraido para a capa.")

        temporario.replace(destino)
        print("CAPA GERADA:", destino, flush=True)
        return destino
    finally:
        temporario.unlink(missing_ok=True)
