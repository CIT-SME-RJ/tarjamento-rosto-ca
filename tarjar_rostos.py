"""
Tarjamento automático de rostos em vídeos de uma pasta.

Baseado no "Guia técnico para tarjamento de rostos de crianças em vídeos
gravados em sala de aula" (SME-Rio, nov/2026):

  - detecção de rostos com o modelo do deface (CenterFace);
  - três efeitos: tarja sólida (recomendado pelo guia), mosaico/pixelização
    (aceitável) e desfoque forte;
  - persistência temporal: em quadros onde o detector falha (giro de cabeça,
    borrão de movimento), reaproveita a detecção mais próxima no tempo;
  - áudio removido por padrão e metadados apagados do arquivo final;
  - registro em CSV de cada vídeo processado.

O vídeo original NUNCA é alterado: o resultado vai para outra pasta.

Uso:
    python tarjar_rostos.py                         # lê ./entrada, grava em ./saida
    python tarjar_rostos.py --efeito mosaico        # quadradinhos
    python tarjar_rostos.py --efeito blur           # desfoque forte
    python tarjar_rostos.py --forma elipse          # efeito em elipse em vez de retângulo
    python tarjar_rostos.py "C:\\videos" -o "C:\\videos_tarjados" --audio manter

ATENÇÃO: a detecção automática pode falhar em rostos de perfil, cobertos, muito
pequenos ou borrados. O vídeo gerado PRECISA de revisão quadro a quadro por uma
segunda pessoa antes de qualquer uso.
"""

import argparse
import csv
import getpass
import hashlib
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

try:
    import cv2
    import imageio.v2 as imageio
    import imageio_ffmpeg
    import numpy as np
    from deface.centerface import CenterFace
except ImportError:
    sys.exit("Dependências ausentes. Rode:\n    pip install -r requirements.txt")

EXTENSOES_VIDEO = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv", ".webm", ".3gp"}
PASTA_SCRIPT = Path(__file__).resolve().parent


# --------------------------------------------------------------------------- utilidades

def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def barra(i: int, total: int, rotulo: str) -> None:
    if total > 0:
        print(f"\r    {rotulo}: {int(100 * i / total):3d}% ({i}/{total})", end="", flush=True)


def fracao_dentro(a, b) -> float:
    """Fração da área da caixa `a` que está dentro da caixa `b` (0 a 1)."""
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    return inter / area_a if area_a > 0 else 1.0


def ampliar_caixa(caixa, escala, largura, altura):
    """Amplia a caixa em torno do centro (equivalente ao --mask-scale do deface)."""
    x1, y1, x2, y2 = caixa
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    w, h = (x2 - x1) * escala, (y2 - y1) * escala
    return (max(0, int(cx - w / 2)), max(0, int(cy - h / 2)),
            min(largura, int(cx + w / 2)), min(altura, int(cy + h / 2)))


# --------------------------------------------------------------------------- detecção

MOLDURA_BORDAS = 0.15  # moldura espelhada de 15% do maior lado do quadro


def detectar(detector, quadro, thresh: float, reforco_bordas: bool) -> list:
    """
    Detecta rostos no quadro. Com `reforco_bordas`, roda uma segunda detecção com
    uma moldura ESPELHADA em volta da imagem: a metade de um rosto cortado pela
    borda é refletida e vira um rosto "inteiro", que o detector reconhece.
    Dessas, só entram as que tocam a borda, têm boa parte visível no quadro
    (descarta reflexos "fantasmas") e ainda não foram cobertas pela detecção normal.
    """
    dets, _ = detector(quadro, threshold=thresh)
    caixas = [tuple(float(v) for v in d[:4]) for d in dets]
    if not reforco_bordas:
        return caixas

    alt, larg = quadro.shape[:2]
    p = int(MOLDURA_BORDAS * max(alt, larg))
    com_moldura = cv2.copyMakeBorder(quadro, p, p, p, p, cv2.BORDER_REFLECT)
    dets_m, _ = detector(com_moldura, threshold=thresh)
    margem_x, margem_y = 0.04 * larg, 0.04 * alt
    quadro_inteiro = (0, 0, larg, alt)
    # Rostos grandes (perto da câmera) o detector normal já pega mesmo cortados;
    # caixas espelhadas enormes costumam ser alarme falso (mesa, roupa refletida).
    tamanho_max = 0.45 * min(larg, alt)
    for d in dets_m:
        c = (float(d[0]) - p, float(d[1]) - p, float(d[2]) - p, float(d[3]) - p)
        toca_borda = (c[0] < margem_x or c[1] < margem_y
                      or c[2] > larg - margem_x or c[3] > alt - margem_y)
        if (toca_borda and fracao_dentro(c, quadro_inteiro) >= 0.25
                and max(c[2] - c[0], c[3] - c[1]) <= tamanho_max
                and all(fracao_dentro(c, a) < 0.3 for a in caixas)):
            caixas.append(c)
    return caixas


# --------------------------------------------------------------------------- persistência

def _continua(c, outras) -> bool:
    """O rosto da caixa `c` aparece (sobreposto) em alguma das `outras` caixas?"""
    return any(fracao_dentro(c, o) > 0.2 or fracao_dentro(o, c) > 0.2 for o in outras)


def preparar_persistencia(deteccoes):
    """
    Para cada quadro j, separa:
      - perdidos[j]: rostos detectados em j que NÃO aparecem em j+1 (o detector os perdeu);
      - surgidos[j]: rostos detectados em j que NÃO apareciam em j-1.
    A persistência é feita POR ROSTO: mesmo que outros rostos continuem sendo
    detectados, um rosto que some tem sua última posição mantida coberta.
    """
    n = len(deteccoes)
    perdidos = [[c for c in deteccoes[j] if j + 1 >= n or not _continua(c, deteccoes[j + 1])]
                for j in range(n)]
    surgidos = [[c for c in deteccoes[j] if j == 0 or not _continua(c, deteccoes[j - 1])]
                for j in range(n)]
    return perdidos, surgidos


def caixas_do_quadro(deteccoes, perdidos, surgidos, i, k):
    """
    Caixas a tarjar no quadro i:
      - as detecções do próprio quadro;
      - a ÚLTIMA posição de cada rosto perdido nos k quadros anteriores;
      - a PRIMEIRA posição de cada rosto que surge nos k quadros seguintes.
    Só as pontas de cada "trilha" são reaproveitadas, então as tarjas continuam
    do tamanho do rosto, sem somar todas as posições do intervalo.
    """
    atuais = list(deteccoes[i])
    if k <= 0:
        return atuais
    n = len(deteccoes)
    extras = [c for j in range(max(0, i - k), i) for c in perdidos[j]]
    extras += [c for j in range(i + 1, min(n, i + k + 1)) for c in surgidos[j]]
    resultado = list(atuais)
    for c in extras:
        if all(fracao_dentro(c, a) < 0.8 for a in resultado):
            resultado.append(c)
    return resultado


# --------------------------------------------------------------------------- efeitos

def aplicar_efeito(quadro, caixa, efeito, forma, intensidade):
    x1, y1, x2, y2 = caixa
    w, h = x2 - x1, y2 - y1
    if w < 2 or h < 2:
        return
    roi = quadro[y1:y2, x1:x2]

    if efeito == "tarja":
        tratado = np.zeros_like(roi)
    elif efeito == "mosaico":
        # "intensidade" = quantos quadradinhos na maior dimensão do rosto (menos = mais forte)
        # em rostos pequenos, garante blocos de no mínimo ~10 px
        blocos = max(2, min(intensidade, max(w, h) // 10))
        escala = blocos / max(w, h)
        pw, ph = max(1, round(w * escala)), max(1, round(h * escala))
        pequeno = cv2.resize(roi, (pw, ph), interpolation=cv2.INTER_AREA)
        tratado = cv2.resize(pequeno, (w, h), interpolation=cv2.INTER_NEAREST)
    else:  # blur
        # reduz muito + desfoca + amplia: desfoque forte, difícil de reverter
        fator = max(2, intensidade)
        pw, ph = max(1, w // fator), max(1, h // fator)
        pequeno = cv2.resize(roi, (pw, ph), interpolation=cv2.INTER_AREA)
        pequeno = cv2.GaussianBlur(pequeno, (0, 0), sigmaX=max(1.0, min(pw, ph) / 4))
        tratado = cv2.resize(pequeno, (w, h), interpolation=cv2.INTER_LINEAR)
        tratado = cv2.GaussianBlur(tratado, (0, 0), sigmaX=max(1.0, min(w, h) / 10))

    if forma == "retangulo":
        roi[:] = tratado
    else:
        mascara = np.zeros((h, w), dtype=np.uint8)
        cv2.ellipse(mascara, (w // 2, h // 2), (w // 2, h // 2), 0, 0, 360, 255, -1)
        roi[mascara > 0] = tratado[mascara > 0]


# --------------------------------------------------------------------------- processamento

# Distorção de voz: deixa a voz mais grave (sem mudar a duração) e mistura cópias
# atrasadas e oscilantes da própria voz (chorus), o que dificulta simplesmente
# "desfazer" a mudança de tom.
# Obs.: NÃO usar o filtro "vibrato" do ffmpeg: ele às vezes gera amostras inválidas
# (NaN) de forma aleatória e o codificador AAC falha.
_TOM_GRAVE = "aresample=44100,asetrate=44100*0.72,aresample=44100,atempo=1.3889"
FILTROS_VOZ = (
    f"{_TOM_GRAVE},chorus=0.6:0.9:50|60:0.4|0.32:0.25|0.4:2|1.3",
    _TOM_GRAVE,  # reserva: só a mudança de tom
)

OPCOES_AUDIO = ("remover", "manter", "distorcer")


def progresso_terminal(etapa: str, atual: int, total: int) -> None:
    barra(atual, total, etapa)
    if total and atual >= total:
        print()


def _rodar_ffmpeg(cmd: list) -> None:
    """Roda o ffmpeg e, se falhar, levanta um erro com a mensagem do próprio ffmpeg."""
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        linhas = [l for l in (r.stderr or "").strip().splitlines() if l.strip()]
        detalhe = "\n".join(linhas[-4:]) or f"código {r.returncode}"
        raise RuntimeError(f"ffmpeg falhou:\n{detalhe}")


def finalizar_arquivo(video_tmp: Path, original: Path, saida: Path, audio: str) -> None:
    """Junta o vídeo tratado com o áudio escolhido e apaga todos os metadados."""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    base = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_tmp)]
    fim = ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact", str(saida)]

    if audio == "remover":
        _rodar_ffmpeg(base + ["-map", "0:v:0", "-c", "copy"] + fim)
        return

    com_audio = base + ["-i", str(original), "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy"]
    if audio == "manter":
        _rodar_ffmpeg(com_audio + ["-c:a", "copy"] + fim)
        return

    # distorcer: tenta cada filtro de voz até um funcionar
    erro = None
    for filtro in FILTROS_VOZ:
        try:
            _rodar_ffmpeg(com_audio + ["-af", filtro, "-c:a", "aac", "-b:a", "128k"] + fim)
            return
        except RuntimeError as e:
            erro = e
    saida.unlink(missing_ok=True)  # não deixa arquivo pela metade
    raise RuntimeError(f"Não foi possível distorcer a voz deste vídeo. "
                       f"Tente com o áudio removido.\n{erro}")


def processar_video(entrada: Path, saida: Path, args, progresso=progresso_terminal) -> dict:
    """
    Trata um vídeo. `args` precisa ter: thresh, reforco_bordas, persistencia,
    mask_scale, efeito, forma, intensidade, audio. `progresso(etapa, atual, total)` é chamado durante
    o processamento (terminal ou barra do app).
    """
    leitor = imageio.get_reader(str(entrada))
    fps = leitor.get_meta_data().get("fps") or 30
    try:
        total = leitor.count_frames()
    except Exception:
        total = 0

    # 1a passada: detectar rostos em todos os quadros (guarda só as caixas)
    detector = CenterFace(in_shape=None, backend="auto")
    deteccoes = []
    for i, quadro in enumerate(leitor):
        deteccoes.append(detectar(detector, quadro, args.thresh, args.reforco_bordas))
        if i % 10 == 0:
            progresso("Detectando rostos", i, total)
    leitor.close()
    n = len(deteccoes)
    progresso("Detectando rostos", n, n)

    k = max(0, round(args.persistencia * fps))
    perdidos, surgidos = preparar_persistencia(deteccoes)
    sem_deteccao = sum(1 for d in deteccoes if not d)
    sem_efeito = 0

    # 2a passada: aplicar o efeito
    with tempfile.TemporaryDirectory() as tmp:
        video_tmp = Path(tmp) / "tarjado.mp4"
        leitor = imageio.get_reader(str(entrada))
        escritor = imageio.get_writer(
            str(video_tmp), fps=fps, codec="libx264", quality=None,
            macro_block_size=2,  # não redimensiona o vídeo
            ffmpeg_params=["-crf", "18", "-preset", "medium"],
        )
        for i, quadro in enumerate(leitor):
            if i >= n:
                break
            quadro = np.ascontiguousarray(quadro)
            alt, larg = quadro.shape[:2]
            caixas = caixas_do_quadro(deteccoes, perdidos, surgidos, i, k)
            if not caixas:
                sem_efeito += 1
            for c in caixas:
                aplicar_efeito(quadro, ampliar_caixa(c, args.mask_scale, larg, alt),
                               args.efeito, args.forma, args.intensidade)
            escritor.append_data(quadro)
            if i % 10 == 0:
                progresso("Aplicando efeito", i, n)
        escritor.close()
        leitor.close()
        progresso("Aplicando efeito", n, n)

        finalizar_arquivo(video_tmp, entrada, saida, args.audio)

    return {"quadros": n, "sem_deteccao": sem_deteccao, "sem_efeito": sem_efeito}


def nome_saida(video: Path, args) -> str:
    sufixo = args.efeito if args.forma == "retangulo" else f"{args.efeito}_{args.forma}"
    return f"{video.stem}_{sufixo}.mp4"


def tratar_e_registrar(video: Path, pasta_out: Path, args,
                       progresso=progresso_terminal, nome_original: str | None = None) -> dict:
    """Processa um vídeo, salva em pasta_out e registra no CSV. Retorna caminho e estatísticas."""
    pasta_out.mkdir(parents=True, exist_ok=True)
    final = pasta_out / nome_saida(Path(nome_original or video.name), args)
    est = processar_video(video, final, args, progresso)
    registrar(pasta_out / "registro_tarjamento.csv", {
        "data_hora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "responsavel_tarjamento": getpass.getuser(),
        "arquivo_original": nome_original or video.name,
        "sha256_original": sha256(video),
        "arquivo_tratado": final.name,
        "sha256_tratado": sha256(final),
        "ferramenta": "deface/CenterFace + ffmpeg (tarjar_rostos.py)",
        "efeito": args.efeito,
        "forma": args.forma,
        "intensidade": args.intensidade,
        "thresh": args.thresh,
        "mask_scale": args.mask_scale,
        "reforco_bordas": "sim" if args.reforco_bordas else "nao",
        "persistencia_s": args.persistencia,
        "audio": args.audio,
        "quadros": est["quadros"],
        "quadros_sem_efeito": est["sem_efeito"],
        "revisado_por": "",  # preencher após a revisão independente
        "data_revisao": "",
        "prazo_eliminacao_original": "",
    })
    return {"arquivo": final, **est}


def registrar(csv_path: Path, linha: dict) -> None:
    """Acrescenta uma linha ao registro. Se surgirem colunas novas (versão nova do
    script), reescreve o arquivo com o cabeçalho ampliado, sem perder linhas antigas."""
    campos = list(linha.keys())
    if csv_path.exists():
        with open(csv_path, newline="", encoding="utf-8-sig") as f:
            leitor = csv.DictReader(f, delimiter=";")
            antigos = leitor.fieldnames or []
            linhas = list(leitor)
        if antigos != campos:
            todos = antigos + [c for c in campos if c not in antigos]
            with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=todos, delimiter=";", restval="")
                w.writeheader()
                w.writerows(linhas + [linha])
            return
    novo = not csv_path.exists()
    with open(csv_path, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos, delimiter=";")
        if novo:
            w.writeheader()
        w.writerow(linha)


# --------------------------------------------------------------------------- CLI

INTENSIDADE_PADRAO = {"tarja": 0, "mosaico": 8, "blur": 8}


def main() -> None:
    p = argparse.ArgumentParser(description="Tarja rostos em todos os vídeos de uma pasta.")
    p.add_argument("pasta_entrada", nargs="?", default=str(PASTA_SCRIPT / "entrada"),
                   help="Pasta com os vídeos originais (padrão: ./entrada)")
    p.add_argument("-o", "--pasta-saida", default=str(PASTA_SCRIPT / "saida"),
                   help="Pasta onde os vídeos tratados serão salvos (padrão: ./saida)")
    p.add_argument("--efeito", choices=["tarja", "mosaico", "blur"], default="tarja",
                   help="tarja = retângulo preto (recomendado pelo guia); "
                        "mosaico = quadradinhos; blur = desfoque forte (padrão: tarja)")
    p.add_argument("--forma", choices=["retangulo", "elipse"], default="retangulo",
                   help="Formato da área tratada (padrão: retangulo)")
    p.add_argument("--intensidade", type=int, default=None,
                   help="mosaico: nº de quadradinhos no rosto (menos = mais forte, padrão 8); "
                        "blur: fator de redução (mais = mais forte, padrão 8)")
    p.add_argument("--mask-scale", type=float, default=1.3,
                   help="Quanto a área tratada passa do rosto detectado (padrão: 1.3)")
    p.add_argument("--thresh", type=float, default=0.2,
                   help="Sensibilidade da detecção; menor = detecta mais (padrão: 0.2)")
    p.add_argument("--sem-reforco-bordas", dest="reforco_bordas", action="store_false",
                   help="Desliga a detecção extra de rostos cortados nas bordas do vídeo "
                        "(fica mais rápido, porém menos seguro)")
    p.add_argument("--persistencia", type=float, default=0.3,
                   help="Até quantos segundos reaproveitar uma detecção quando o rosto "
                        "não é detectado (padrão: 0.3; 0 = desliga)")
    p.add_argument("--audio", choices=OPCOES_AUDIO, default="remover",
                   help="remover = sem áudio (padrão, mais seguro); manter = áudio original; "
                        "distorcer = altera a voz (NÃO esconde nomes falados)")
    p.add_argument("--sobrescrever", action="store_true",
                   help="Reprocessa vídeos que já têm saída")
    args = p.parse_args()
    if args.intensidade is None:
        args.intensidade = INTENSIDADE_PADRAO[args.efeito]

    pasta_in = Path(args.pasta_entrada).resolve()
    pasta_out = Path(args.pasta_saida).resolve()
    if not pasta_in.is_dir():
        sys.exit(f"Pasta de entrada não encontrada: {pasta_in}")
    pasta_out.mkdir(parents=True, exist_ok=True)

    videos = sorted(v for v in pasta_in.iterdir()
                    if v.is_file() and v.suffix.lower() in EXTENSOES_VIDEO)
    if not videos:
        sys.exit(f"Nenhum vídeo encontrado em {pasta_in}")

    print(f"{len(videos)} vídeo(s) em {pasta_in}")
    print(f"Efeito: {args.efeito} | forma: {args.forma} | áudio: {args.audio}\n")
    registro = pasta_out / "registro_tarjamento.csv"
    ok, falhas = 0, []

    for i, video in enumerate(videos, 1):
        final = pasta_out / nome_saida(video, args)
        if final.exists() and not args.sobrescrever:
            print(f"[{i}/{len(videos)}] Pulando (já existe): {final.name}")
            continue

        print(f"[{i}/{len(videos)}] {video.name}")
        try:
            est = tratar_e_registrar(video, pasta_out, args)
            print(f"    OK -> {est['arquivo']}")
            print(f"    Quadros: {est['quadros']} | sem detecção: {est['sem_deteccao']} "
                  f"| sem nenhum efeito (revisar com atenção): {est['sem_efeito']}\n")
            ok += 1
        except Exception as e:  # segue para o próximo vídeo
            print(f"\n    ERRO ao processar {video.name}: {e}\n")
            falhas.append(video.name)

    print(f"Concluído: {ok} vídeo(s) processado(s), {len(falhas)} falha(s).")
    if falhas:
        print("Falharam:", ", ".join(falhas))
    print(f"Registro: {registro}")
    print("\nLEMBRETE: revise o vídeo quadro a quadro (segunda pessoa) antes de qualquer uso.")


if __name__ == "__main__":
    main()
