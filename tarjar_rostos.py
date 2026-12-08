"""
Tarjamento automático de rostos em vídeos de uma pasta.

Baseado no "Guia técnico para tarjamento de rostos de crianças em vídeos
gravados em sala de aula" (SME-Rio, nov/2026):

  - detecção de rostos com o modelo do deface (CenterFace);
  - três efeitos: tarja sólida (recomendado pelo guia), mosaico/pixelização
    (aceitável) e desfoque forte;
  - reforço de bordas: detecta rostos cortados pela borda do vídeo;
  - persistência por rosto: quando o detector perde um rosto por alguns quadros
    (giro de cabeça, borrão), a última posição dele continua coberta;
  - exceção opcional: um rosto escolhido (ex.: a professora) fica sem tarja
    quando reconhecido com segurança; na dúvida, tarja;
  - áudio removido por padrão e metadados apagados do arquivo final;
  - registro em CSV de cada vídeo processado.

O vídeo original NUNCA é alterado: o resultado vai para outra pasta.

Uso:
    python tarjar_rostos.py                         # lê ./entrada, grava em ./saida
    python tarjar_rostos.py --efeito mosaico        # quadradinhos
    python tarjar_rostos.py --efeito blur           # desfoque forte
    python tarjar_rostos.py --forma elipse          # efeito em elipse em vez de retângulo
    python tarjar_rostos.py "C:\\videos" -o "C:\\videos_tarjados" --audio manter
    python tarjar_rostos.py --nao-tarjar professora.jpg   # não tarja esse rosto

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
if getattr(sys, "frozen", False):  # executável (PyInstaller)
    PASTA_SCRIPT = Path(sys.executable).resolve().parent  # entrada/, saida/ ficam ao lado do .exe
    PASTA_RECURSOS = Path(sys._MEIPASS)                   # arquivos embutidos (modelos)
else:
    PASTA_SCRIPT = PASTA_RECURSOS = Path(__file__).resolve().parent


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


def detectar(detector, quadro, thresh: float, reforco_bordas: bool):
    """
    Detecta rostos no quadro. Retorna (caixas, pontos): `pontos[i]` são os 5 pontos
    do rosto i (olhos, nariz, cantos da boca) ou None quando não disponíveis.

    Com `reforco_bordas`, roda uma segunda detecção com uma moldura ESPELHADA em
    volta da imagem: a metade de um rosto cortado pela borda é refletida e vira um
    rosto "inteiro", que o detector reconhece. Dessas, só entram as que tocam a
    borda, têm boa parte visível no quadro (descarta reflexos "fantasmas") e ainda
    não foram cobertas pela detecção normal.
    """
    dets, lms = detector(quadro, threshold=thresh)
    caixas = [tuple(float(v) for v in d[:4]) for d in dets]
    pontos = [np.asarray(l, dtype=np.float32) for l in lms]
    if not reforco_bordas:
        return caixas, pontos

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
            pontos.append(None)  # rosto cortado: não dá para reconhecer quem é
    return caixas, pontos


# --------------------------------------------------------------------------- exceção (rosto que NÃO será tarjado)
#
# Reconhecimento facial com o modelo SFace (OpenCV) + acompanhamento quadro a quadro.
# Regra geral: NA DÚVIDA, TARJA.
#   1. Cada rosto é seguido quadro a quadro numa "trilha", SÓ enquanto a ligação
#      entre quadros vizinhos é inequívoca: caixas bem sobrepostas, tamanho parecido
#      e nenhum outro rosto por perto. Se dois rostos se aproximam/cruzam, a trilha
#      é encerrada.
#   2. Um trecho da trilha só é liberado se tiver pelo menos 3 quadros em que o rosto
#      foi reconhecido com segurança (semelhança >= limiar, rosto nítido e inteiro).
#   3. A partir desses quadros, a liberação se estende pela trilha (ex.: quando a
#      pessoa vira de lado, borra ou encosta na borda), até ALCANCE segundos.
#   4. Se, no meio da trilha, aparece um rosto nítido claramente diferente
#      (semelhança < VETO), a trilha é cortada ali.
# As "assinaturas" dos rostos (dados biométricos) ficam só na memória: nunca são
# salvas em arquivo.

URL_MODELO_RECONHECIMENTO = ("https://github.com/opencv/opencv_zoo/raw/main/models/"
                             "face_recognition_sface/face_recognition_sface_2021dec.onnx")
SHA256_MODELO_RECONHECIMENTO = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"
_MODELO_RECONHECIMENTO = Path("modelos") / "face_recognition_sface_2021dec.onnx"
# usa o modelo embutido no executável, se houver; senão, o da pasta modelos/ (baixado na 1ª vez)
ARQUIVO_MODELO_RECONHECIMENTO = next(
    (p / _MODELO_RECONHECIMENTO for p in (PASTA_RECURSOS, PASTA_SCRIPT)
     if (p / _MODELO_RECONHECIMENTO).exists()),
    PASTA_SCRIPT / _MODELO_RECONHECIMENTO)

LIMIAR_EXCECAO = 0.5          # semelhança mínima (cosseno) para considerar "a mesma pessoa"
LIMIAR_EXCECAO_MINIMO = 0.4   # abaixo disso o risco de confundir pessoas é alto demais
TAMANHO_MIN_VERIFICAVEL = 40  # px: rostos menores que isso não são verificáveis
CONFIRMACOES_MIN_TRILHA = 3   # nº mínimo de quadros reconhecidos com segurança no trecho
VETO_EXCECAO = 0.25           # rosto nítido abaixo disso: "não parece a pessoa" (2 seguidos cortam a trilha)
VETO_FORTE = 0.15             # rosto nítido abaixo disso: "certamente outra pessoa" (1 já corta)
ALCANCE_EXCECAO_S = 2.0       # até quantos segundos a liberação se estende a partir de um reconhecimento
TRILHA_LACUNA = 3             # quadros que o detector pode "perder" o rosto sem encerrar a trilha
TRILHA_IOU_MIN = 0.3          # sobreposição mínima entre caixas de quadros vizinhos
TRILHA_IOU_MIN_LACUNA = 0.5   # idem, quando o detector perdeu o rosto por alguns quadros
TRILHA_AMBIGUO = 0.15         # se outro rosto tiver sobreposição acima disso, a ligação é ambígua


def obter_reconhecedor():
    """Carrega o modelo de reconhecimento facial (baixa na primeira vez, ~37 MB)."""
    arq = ARQUIVO_MODELO_RECONHECIMENTO
    if not arq.exists():
        import urllib.request
        arq.parent.mkdir(parents=True, exist_ok=True)
        tmp = arq.with_suffix(".baixando")
        print(f"Baixando modelo de reconhecimento facial para {arq} ...")
        urllib.request.urlretrieve(URL_MODELO_RECONHECIMENTO, tmp)
        if sha256(tmp) != SHA256_MODELO_RECONHECIMENTO:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("O modelo baixado não confere (hash diferente). Download cancelado.")
        tmp.replace(arq)
    elif sha256(arq) != SHA256_MODELO_RECONHECIMENTO:
        raise RuntimeError(f"O arquivo do modelo foi alterado ou está corrompido: {arq}\n"
                           "Apague-o para que seja baixado de novo.")
    return cv2.FaceRecognizerSF.create(str(arq), "")


def verificavel(caixa, largura, altura) -> bool:
    """Dá para reconhecer quem é? Rostos pequenos ou encostados na borda: não."""
    w, h = caixa[2] - caixa[0], caixa[3] - caixa[1]
    m = 0.02
    return (min(w, h) >= TAMANHO_MIN_VERIFICAVEL
            and caixa[0] > m * largura and caixa[1] > m * altura
            and caixa[2] < (1 - m) * largura and caixa[3] < (1 - m) * altura)


def assinatura(reconhecedor, quadro_bgr, caixa, pontos):
    """Vetor que representa o rosto (usado só para comparar; nunca é salvo)."""
    p = np.asarray(pontos, dtype=np.float32).reshape(5, 2)
    olhos = p[:2][np.argsort(p[:2, 0])]
    boca = p[3:5][np.argsort(p[3:5, 0])]
    linha = np.array([caixa[0], caixa[1], caixa[2] - caixa[0], caixa[3] - caixa[1],
                      *olhos.ravel(), *p[2], *boca.ravel(), 1.0], dtype=np.float32)
    return reconhecedor.feature(reconhecedor.alignCrop(quadro_bgr, linha)).copy()


def semelhanca(reconhecedor, assin, referencias) -> float:
    return max(float(reconhecedor.match(r, assin, cv2.FaceRecognizerSF_FR_COSINE))
               for r in referencias)


def rostos_para_escolha(quadro_rgb, detector, reconhecedor) -> list:
    """Rostos de um quadro (ou foto) que podem ser escolhidos como referência."""
    caixas, pontos = detectar(detector, quadro_rgb, 0.3, reforco_bordas=False)
    alt, larg = quadro_rgb.shape[:2]
    bgr = cv2.cvtColor(quadro_rgb, cv2.COLOR_RGB2BGR)
    rostos = []
    for c, p in zip(caixas, pontos):
        ok = p is not None and verificavel(c, larg, alt)
        rostos.append({"caixa": c, "verificavel": ok,
                       "assinatura": assinatura(reconhecedor, bgr, c, p) if ok else None})
    return rostos


def referencias_de_fotos(caminhos) -> list:
    """Uma assinatura por foto, a partir do maior rosto verificável de cada uma."""
    detector = CenterFace(in_shape=None, backend="auto")
    reconhecedor = obter_reconhecedor()
    refs = []
    for c in caminhos:
        img = imageio.imread(str(c))
        if img.ndim == 2:
            img = np.stack([img] * 3, axis=-1)
        img = np.ascontiguousarray(img[..., :3])
        rostos = [r for r in rostos_para_escolha(img, detector, reconhecedor) if r["verificavel"]]
        if not rostos:
            raise RuntimeError(f"Nenhum rosto nítido encontrado na foto de referência: {c}")
        maior = max(rostos, key=lambda r: (r["caixa"][2] - r["caixa"][0]) * (r["caixa"][3] - r["caixa"][1]))
        refs.append(maior["assinatura"])
    return refs


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    uniao = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / uniao if uniao > 0 else 0.0


def _area(c) -> float:
    return max(1e-6, (c[2] - c[0]) * (c[3] - c[1]))


def montar_trilhas(deteccoes, com_pontos) -> list:
    """
    Acompanha cada rosto quadro a quadro. Retorna trilhas: listas de (quadro, índice).
    Uma detecção só continua uma trilha se a ligação for INEQUÍVOCA: é a melhor
    correspondência das duas partes, não há outro rosto disputando (sobreposição
    > TRILHA_AMBIGUO) e o tamanho não muda bruscamente. Na dúvida, a trilha acaba.
    Detecções do reforço de bordas (sem pontos do rosto) não entram em trilhas.
    """
    trilhas, abertas = [], []
    for j in range(len(deteccoes)):
        dets = [i for i, ok in enumerate(com_pontos[j]) if ok]
        abertas = [t for t in abertas if j - trilhas[t][-1][0] <= TRILHA_LACUNA + 1]
        sobrep = {(t, d): _iou(deteccoes[trilhas[t][-1][0]][trilhas[t][-1][1]], deteccoes[j][d])
                  for t in abertas for d in dets}
        ligadas, usadas, encerrar = set(), set(), set()
        for d in dets:
            cands = sorted(((sobrep[(t, d)], t) for t in abertas), reverse=True)
            if not cands or cands[0][0] < TRILHA_IOU_MIN:
                continue
            valor, t = cands[0]
            if j - trilhas[t][-1][0] > 1 and valor < TRILHA_IOU_MIN_LACUNA:
                continue  # depois de quadros sem detecção, exige sobreposição maior
            outra_trilha = cands[1][0] if len(cands) > 1 else 0.0
            outro_rosto = max((sobrep[(t, d2)] for d2 in dets if d2 != d), default=0.0)
            ultima = deteccoes[trilhas[t][-1][0]][trilhas[t][-1][1]]
            razao = _area(deteccoes[j][d]) / _area(ultima)
            if (outra_trilha >= TRILHA_AMBIGUO or outro_rosto >= TRILHA_AMBIGUO
                    or not 0.5 <= razao <= 2.0 or t in ligadas):
                encerrar.add(t)  # ligação duvidosa: não continua essa trilha
                continue
            trilhas[t].append((j, d))
            ligadas.add(t)
            usadas.add(d)
        abertas = [t for t in abertas if t not in encerrar]
        for d in dets:
            if d not in usadas:
                trilhas.append([(j, d)])
                abertas.append(len(trilhas) - 1)
    return trilhas


def definir_isentos(deteccoes, com_pontos, semelhancas, limiar, alcance_quadros) -> list:
    """
    Decide, quadro a quadro, quais caixas NÃO serão tarjadas (ver regras no topo
    desta seção). `semelhancas[j][i]` é None quando o rosto não é verificável.
    """
    isentos = [set() for _ in deteccoes]
    for trilha in montar_trilhas(deteccoes, com_pontos):
        # corta a trilha onde aparece um rosto nítido que NÃO é a pessoa:
        # um quadro "certamente outra pessoa" ou dois seguidos "não parece a pessoa".
        # Um quadro baixo isolado (ex.: no meio de um giro de cabeça) não corta,
        # mas esse quadro em si continua tarjado.
        trechos, atual, baixos_seguidos = [], [], 0
        for (j, d) in trilha:
            s = semelhancas[j][d]
            baixo = s is not None and s < VETO_EXCECAO
            baixos_seguidos = baixos_seguidos + 1 if baixo else (0 if s is not None else baixos_seguidos)
            if baixo and (s < VETO_FORTE or baixos_seguidos >= 2):
                if atual:
                    trechos.append(atual)
                atual = []
            elif not baixo:
                atual.append((j, d))
        if atual:
            trechos.append(atual)

        for trecho in trechos:
            reconhecidos = [j for (j, d) in trecho
                            if semelhancas[j][d] is not None and semelhancas[j][d] >= limiar]
            if len(reconhecidos) < CONFIRMACOES_MIN_TRILHA:
                continue
            for (j, d) in trecho:
                c = deteccoes[j][d]
                pequeno = min(c[2] - c[0], c[3] - c[1]) < TAMANHO_MIN_VERIFICAVEL
                if pequeno and j not in reconhecidos:
                    continue  # rosto pequeno só é liberado se ele mesmo for reconhecido
                if min(abs(j - r) for r in reconhecidos) <= alcance_quadros:
                    isentos[j].add(c)
    return isentos


MARCACAO_JANELA = 5     # a marcação procura o rosto clicado até 5 quadros antes/depois
MARCACAO_IOU_MIN = 0.5  # sobreposição mínima entre a caixa clicada e a detecção


def isentos_por_marcacao(deteccoes, com_pontos, marcacoes) -> tuple:
    """
    Marcação manual: uma pessoa clicou no rosto que NÃO deve ser tarjado em um ou mais
    momentos do vídeo, olhando a imagem (sem reconhecimento facial; serve para rostos
    pequenos). Cada clique libera a trilha inteira daquele rosto: o trecho, para trás e
    para frente, em que ele é acompanhado quadro a quadro SEM DÚVIDA (ver montar_trilhas).
    Quando outro rosto chega perto, o detector perde o rosto ou ele muda de lugar, a
    trilha acaba e o rosto volta a ser tarjado até o próximo clique.
    `marcacoes`: lista de (quadro, caixa). Retorna (isentos, nº de cliques encontrados).
    """
    n = len(deteccoes)
    isentos = [set() for _ in range(n)]
    if not marcacoes:
        return isentos, 0
    trilhas = montar_trilhas(deteccoes, com_pontos)
    trilha_de = {pos: t for t, trilha in enumerate(trilhas) for pos in trilha}
    encontradas = 0
    for quadro, caixa in marcacoes:
        # o quadro pedido pode diferir um pouco do lido no processamento (vídeo com
        # taxa de quadros variável): procura a mesma caixa nos quadros vizinhos
        candidatos = [(_iou(caixa, c) - 0.01 * abs(j - quadro), j, d)
                      for j in range(max(0, quadro - MARCACAO_JANELA),
                                     min(n, quadro + MARCACAO_JANELA + 1))
                      for d, c in enumerate(deteccoes[j]) if com_pontos[j][d]
                      and _iou(caixa, c) >= MARCACAO_IOU_MIN]
        if not candidatos:
            continue
        _, j, d = max(candidatos)
        encontradas += 1
        for (jj, dd) in trilhas[trilha_de[(j, d)]]:
            isentos[jj].add(deteccoes[jj][dd])
    return isentos, encontradas


def preparar_areas(areas, larg, alt) -> list:
    """
    Área sem tarja: regiões do vídeo desenhadas à mão (laço) em que NENHUM rosto é
    tarjado, num intervalo de quadros. `areas`: lista de dicts com "pontos" (contorno,
    em pixels do vídeo), "inicio" e "fim" (quadros, inclusive). Retorna máscaras prontas.
    """
    prontas = []
    for a in areas or []:
        if len(a.get("pontos", [])) < 3:
            continue
        mascara = np.zeros((alt, larg), np.uint8)
        cv2.fillPoly(mascara, [np.array(a["pontos"], np.int32).reshape(-1, 1, 2)], 1)
        prontas.append((int(a.get("inicio", 0)), int(a.get("fim", 10 ** 9)), mascara))
    return prontas


def na_area(caixa, i, areas_prontas) -> bool:
    """O centro do rosto está dentro de alguma área sem tarja ativa no quadro i?"""
    for inicio, fim, mascara in areas_prontas:
        if inicio <= i <= fim:
            alt, larg = mascara.shape
            cx = min(larg - 1, max(0, int((caixa[0] + caixa[2]) / 2)))
            cy = min(alt - 1, max(0, int((caixa[1] + caixa[3]) / 2)))
            if mascara[cy, cx]:
                return True
    return False


def tarjas_do_quadro(tarjas, i, larg, alt) -> list:
    """
    Tarja manual: retângulos desenhados à mão que SEMPRE recebem o efeito no intervalo de
    quadros escolhido, haja rosto detectado ou não (para rostos que o detector não vê,
    como de perfil). `tarjas`: lista de dicts com "caixa" (x1, y1, x2, y2 em pixels do
    vídeo), "inicio" e "fim" (quadros, inclusive).
    """
    caixas = []
    for t in tarjas or []:
        if int(t.get("inicio", 0)) <= i <= int(t.get("fim", 10 ** 9)):
            x1, y1, x2, y2 = t["caixa"]
            x1, x2 = sorted((max(0, int(x1)), min(larg, int(round(x2)))))
            y1, y2 = sorted((max(0, int(y1)), min(alt, int(round(y2)))))
            if x2 - x1 >= 2 and y2 - y1 >= 2:
                caixas.append((x1, y1, x2, y2))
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


def caixas_do_quadro(deteccoes, perdidos, surgidos, i, k, isentos=None):
    """
    Caixas a tarjar no quadro i:
      - as detecções do próprio quadro;
      - a ÚLTIMA posição de cada rosto perdido nos k quadros anteriores;
      - a PRIMEIRA posição de cada rosto que surge nos k quadros seguintes.
    Só as pontas de cada "trilha" são reaproveitadas, então as tarjas continuam
    do tamanho do rosto, sem somar todas as posições do intervalo.
    Caixas em `isentos[j]` (rosto escolhido para não ser tarjado) ficam de fora.
    """
    livre = (lambda j, c: c in isentos[j]) if isentos else (lambda j, c: False)
    atuais = [c for c in deteccoes[i] if not livre(i, c)]
    if k <= 0:
        return atuais
    n = len(deteccoes)
    extras = [c for j in range(max(0, i - k), i) for c in perdidos[j] if not livre(j, c)]
    extras += [c for j in range(i + 1, min(n, i + k + 1)) for c in surgidos[j]
               if not livre(j, c)]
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


# --------------------------------------------------------------------------- marca d'água

POSICOES_MARCA = ["superior-esquerda", "superior-centro", "superior-direita",
                  "centro-esquerda", "centro", "centro-direita",
                  "inferior-esquerda", "inferior-centro", "inferior-direita",
                  "diagonal",            # um texto grande cruzando o vídeo de canto a canto
                  "diagonal-repetida"]   # o texto repetido em faixas diagonais no vídeo todo
# altura das letras, em fração do menor lado do vídeo (funciona em vídeo em pé ou deitado)
TAMANHOS_MARCA = {"pequeno": 0.035, "medio": 0.055, "grande": 0.09}
# "diagonal": comprimento do texto, em fração da diagonal do vídeo
TAMANHOS_DIAGONAL = {"pequeno": 0.5, "medio": 0.7, "grande": 0.9}
FONTES_MARCA = ["arialbd.ttf", "arial.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"]


def _fonte_marca(px: int):
    from PIL import ImageFont
    for nome in FONTES_MARCA:
        try:
            return ImageFont.truetype(nome, px)
        except OSError:
            continue
    return ImageFont.load_default(size=px)


def _texto_rgba(texto: str, px: int):
    """Texto branco com contorno preto (legível em qualquer fundo), recortado justo."""
    from PIL import Image, ImageDraw
    fonte = _fonte_marca(px)
    contorno = max(1, px // 12)
    caixa = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox(
        (0, 0), texto, font=fonte, stroke_width=contorno)
    img = Image.new("RGBA", (caixa[2] - caixa[0], caixa[3] - caixa[1]), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((-caixa[0], -caixa[1]), texto, font=fonte, fill=(255, 255, 255, 255),
                             stroke_width=contorno, stroke_fill=(0, 0, 0, 255))
    return img


def _marca_diagonal(texto, larg, alt, tamanho, repetida):
    """Imagem RGBA do tamanho do quadro com o texto na diagonal (único ou repetido)."""
    import math
    from PIL import Image
    diagonal = math.hypot(larg, alt)
    angulo = math.degrees(math.atan2(alt, larg))  # de baixo-esquerda para cima-direita
    if not repetida:
        largura_100 = _texto_rgba(texto, 100).width
        px = max(10, int(100 * diagonal * TAMANHOS_DIAGONAL[tamanho] / largura_100))
        img = _texto_rgba(texto, px).rotate(angulo, expand=True, resample=Image.BICUBIC)
        x0, y0 = (img.width - larg) // 2, (img.height - alt) // 2
        return img.crop((x0, y0, x0 + larg, y0 + alt))  # centraliza (fora da imagem = transparente)
    # repetida: ladrilha o texto numa tela quadrada maior, gira e recorta o centro
    angulo = min(angulo, 45.0)  # faixas muito inclinadas ficam difíceis de ler
    px = max(10, round(min(larg, alt) * TAMANHOS_MARCA[tamanho]))
    peca = _texto_rgba(texto, px)
    passo_x, passo_y = peca.width + px * 2, peca.height * 3
    lado = int(diagonal) + 2 * passo_x  # sobra para as linhas deslocadas e para o giro
    grande = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    for n, y in enumerate(range(0, lado - peca.height, passo_y)):
        desloc = (passo_x // 2) * (n % 2)  # linhas alternadas, como tijolos
        for x in range(desloc, lado - peca.width, passo_x):
            grande.alpha_composite(peca, (x, y))
    grande = grande.rotate(angulo, resample=Image.BICUBIC)
    x0, y0 = (lado - larg) // 2, (lado - alt) // 2
    return grande.crop((x0, y0, x0 + larg, y0 + alt))


def preparar_marca(texto, larg, alt, posicao="inferior-direita", tamanho="medio",
                   opacidade=70):
    """Desenha a marca d'água uma vez, para o tamanho de quadro larg x alt. Retorna o que
    `aplicar_marca` precisa (só os pixels com texto), ou None se não houver texto."""
    texto = (texto or "").strip()
    if not texto:
        return None
    opac = max(0, min(100, opacidade)) / 100.0
    if posicao.startswith("diagonal"):
        rgba = np.asarray(_marca_diagonal(texto, larg, alt, tamanho,
                                          posicao == "diagonal-repetida"), dtype=np.float32)
        ys, xs = np.nonzero(rgba[:, :, 3])
        if not len(xs):
            return None
        return _pixels_marca(rgba, 0, 0, larg, opac)

    menor = min(larg, alt)
    px = max(10, round(menor * TAMANHOS_MARCA[tamanho]))
    margem = max(4, round(menor * 0.03))
    img = _texto_rgba(texto, px)
    if img.width > larg - 2 * margem and px > 10:  # texto longo: diminui até caber
        px = max(10, int(px * (larg - 2 * margem) / img.width) - 1)
        img = _texto_rgba(texto, px)
    rgba = np.asarray(img, dtype=np.float32)
    h, w = min(img.height, alt), min(img.width, larg)
    rgba = rgba[:h, :w]

    vertical, horizontal = posicao.split("-") if "-" in posicao else ("centro", "centro")
    x = {"esquerda": margem, "centro": (larg - w) // 2, "direita": larg - w - margem}[horizontal]
    y = {"superior": margem, "centro": (alt - h) // 2, "inferior": alt - h - margem}[vertical]
    x, y = max(0, min(x, larg - w)), max(0, min(y, alt - h))
    return _pixels_marca(rgba, x, y, larg, opac)


def _pixels_marca(rgba, x, y, larg, opac):
    """Guarda só os pixels com texto: posição no quadro (índice linear), cor e transparência."""
    ys, xs = np.nonzero(rgba[:, :, 3])
    if not len(xs):
        return None
    pix = rgba[ys, xs]
    return {"indices": (ys + y) * larg + (xs + x),
            "cor": pix[:, :3],
            "alfa": pix[:, 3:4] / 255.0 * opac}


def aplicar_marca(quadro, marca) -> None:
    """Mistura a marca d'água no quadro (que precisa ser contíguo na memória)."""
    if marca is None:
        return
    plano = quadro.reshape(-1, quadro.shape[2])  # visão do mesmo quadro, sem cópia
    i, alfa = marca["indices"], marca["alfa"]
    plano[i] = (plano[i] * (1 - alfa) + marca["cor"] * alfa).astype(np.uint8)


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
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # sem janela preta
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


def processar_video(entrada: Path, saida: Path, args, progresso=progresso_terminal,
                    marcacoes=None, areas=None, tarjas=None) -> dict:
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

    # 1a passada: detectar rostos em todos os quadros (guarda só as caixas) e,
    # se houver rosto escolhido para não tarjar, comparar cada rosto com ele
    referencias = getattr(args, "referencias", None) or []
    limiar = max(LIMIAR_EXCECAO_MINIMO, getattr(args, "limiar_excecao", LIMIAR_EXCECAO))
    reconhecedor = obter_reconhecedor() if referencias else None
    detector = CenterFace(in_shape=None, backend="auto")
    deteccoes, com_pontos, semelhancas = [], [], []
    for i, quadro in enumerate(leitor):
        caixas, pontos = detectar(detector, quadro, args.thresh, args.reforco_bordas)
        deteccoes.append(caixas)
        com_pontos.append([p is not None for p in pontos])
        if reconhecedor is not None:
            alt, larg = quadro.shape[:2]
            bgr, sims = None, []
            for c, p in zip(caixas, pontos):
                if p is None or not verificavel(c, larg, alt):
                    sims.append(None)  # não verificável -> será tarjado
                    continue
                if bgr is None:
                    bgr = cv2.cvtColor(quadro, cv2.COLOR_RGB2BGR)
                sims.append(semelhanca(reconhecedor, assinatura(reconhecedor, bgr, c, p),
                                       referencias))
            semelhancas.append(sims)
        if i % 10 == 0:
            progresso("Detectando rostos", i, total)
    leitor.close()
    n = len(deteccoes)
    progresso("Detectando rostos", n, n)

    isentos = (definir_isentos(deteccoes, com_pontos, semelhancas, limiar,
                               round(ALCANCE_EXCECAO_S * fps))
               if reconhecedor else None)
    marcacoes_encontradas = 0
    if marcacoes:  # rosto marcado à mão (cliques na janela de escolha)
        manuais, marcacoes_encontradas = isentos_por_marcacao(deteccoes, com_pontos, marcacoes)
        isentos = manuais if isentos is None else [a | b for a, b in zip(isentos, manuais)]
    deteccoes_isentas = sum(len(s) for s in isentos) if isentos else 0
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
        marca = None
        areas_prontas = None
        quadros_com_area = 0
        quadros_com_tarja_manual = 0
        for i, quadro in enumerate(leitor):
            if i >= n:
                break
            quadro = np.ascontiguousarray(quadro)
            alt, larg = quadro.shape[:2]
            caixas = caixas_do_quadro(deteccoes, perdidos, surgidos, i, k, isentos)
            if areas:  # área sem tarja desenhada à mão: rostos com o centro dentro ficam livres
                if areas_prontas is None:
                    areas_prontas = preparar_areas(areas, larg, alt)
                fora = [c for c in caixas if not na_area(c, i, areas_prontas)]
                quadros_com_area += len(fora) < len(caixas)
                caixas = fora
            manuais = tarjas_do_quadro(tarjas, i, larg, alt)
            quadros_com_tarja_manual += bool(manuais)
            if not caixas and not manuais:
                sem_efeito += 1
            for c in caixas:
                aplicar_efeito(quadro, ampliar_caixa(c, args.mask_scale, larg, alt),
                               args.efeito, args.forma, args.intensidade)
            for c in manuais:  # tarja manual: exatamente o retângulo desenhado
                aplicar_efeito(quadro, c, args.efeito, "retangulo", args.intensidade)
            if i == 0:
                marca = preparar_marca(getattr(args, "marca_texto", ""), larg, alt,
                                       getattr(args, "marca_posicao", "inferior-direita"),
                                       getattr(args, "marca_tamanho", "medio"),
                                       getattr(args, "marca_opacidade", 70))
            aplicar_marca(quadro, marca)
            escritor.append_data(quadro)
            if i % 10 == 0:
                progresso("Aplicando efeito", i, n)
        escritor.close()
        leitor.close()
        progresso("Aplicando efeito", n, n)

        finalizar_arquivo(video_tmp, entrada, saida, args.audio)

    return {"quadros": n, "sem_deteccao": sem_deteccao, "sem_efeito": sem_efeito,
            "deteccoes_isentas": deteccoes_isentas,
            "marcacoes": len(marcacoes or []), "marcacoes_encontradas": marcacoes_encontradas,
            "quadros_com_excecao": sum(1 for s in isentos if s) if isentos else 0,
            "areas": len(areas or []), "quadros_com_area": quadros_com_area,
            "tarjas": len(tarjas or []), "quadros_com_tarja_manual": quadros_com_tarja_manual}


def nome_saida(video: Path, args) -> str:
    sufixo = args.efeito if args.forma == "retangulo" else f"{args.efeito}_{args.forma}"
    return f"{video.stem}_{sufixo}.mp4"


def tratar_e_registrar(video: Path, pasta_out: Path, args,
                       progresso=progresso_terminal, nome_original: str | None = None) -> dict:
    """Processa um vídeo, salva em pasta_out e registra no CSV. Retorna caminho e estatísticas."""
    pasta_out.mkdir(parents=True, exist_ok=True)
    final = pasta_out / nome_saida(Path(nome_original or video.name), args)
    marcacoes = (getattr(args, "marcacoes", None) or {}).get(nome_original or video.name, [])
    areas = (getattr(args, "areas", None) or {}).get(nome_original or video.name, [])
    tarjas = (getattr(args, "tarjas", None) or {}).get(nome_original or video.name, [])
    est = processar_video(video, final, args, progresso, marcacoes, areas, tarjas)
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
        "excecao_rosto": _descrever_excecao(args, marcacoes),
        "area_sem_tarja": (f"sim ({len(areas)} área(s))" if areas else "nao"),
        "quadros_com_rosto_na_area": est["quadros_com_area"],
        "tarja_manual": (f"sim ({len(tarjas)} retângulo(s))" if tarjas else "nao"),
        "quadros_com_tarja_manual": est["quadros_com_tarja_manual"],
        "quadros_com_rosto_sem_tarja": est["quadros_com_excecao"],
        "marca_dagua": (f"{args.marca_texto.strip()} ({args.marca_posicao}, {args.marca_tamanho}, "
                        f"{args.marca_opacidade}%)"
                        if getattr(args, "marca_texto", "").strip() else "nao"),
        "revisado_por": "",  # preencher após a revisão independente
        "data_revisao": "",
        "prazo_eliminacao_original": "",
    })
    return {"arquivo": final, **est}


def _descrever_excecao(args, marcacoes) -> str:
    partes = []
    if getattr(args, "referencias", None):
        partes.append(f"{len(args.referencias)} referência(s)")
    if marcacoes:
        partes.append(f"{len(marcacoes)} marcação(ões) manual(is)")
    return f"sim ({', '.join(partes)})" if partes else "nao"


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
    p.add_argument("--nao-tarjar", nargs="+", metavar="FOTO", default=None,
                   help="Foto(s) do rosto de uma pessoa que NÃO deve ser tarjada "
                        "(ex.: a professora). Use fotos nítidas, de frente.")
    p.add_argument("--limiar-excecao", type=float, default=LIMIAR_EXCECAO,
                   help=f"Semelhança mínima para não tarjar (padrão: {LIMIAR_EXCECAO}; "
                        f"mínimo permitido: {LIMIAR_EXCECAO_MINIMO}). Maior = mais seguro.")
    p.add_argument("--marca-dagua", dest="marca_texto", metavar="TEXTO", default="",
                   help='Texto escrito sobre o vídeo (ex.: "SME-Rio - uso interno")')
    p.add_argument("--marca-posicao", choices=POSICOES_MARCA, default="inferior-direita",
                   help="Onde fica a marca d'água (padrão: inferior-direita)")
    p.add_argument("--marca-tamanho", choices=list(TAMANHOS_MARCA), default="medio",
                   help="Tamanho da marca d'água (padrão: medio)")
    p.add_argument("--marca-opacidade", type=int, default=70,
                   help="Opacidade da marca d'água, de 10 a 100 (padrão: 70)")
    p.add_argument("--sobrescrever", action="store_true",
                   help="Reprocessa vídeos que já têm saída")
    args = p.parse_args()
    if args.intensidade is None:
        args.intensidade = INTENSIDADE_PADRAO[args.efeito]
    if args.limiar_excecao < LIMIAR_EXCECAO_MINIMO:
        sys.exit(f"--limiar-excecao não pode ser menor que {LIMIAR_EXCECAO_MINIMO} "
                 "(risco alto de deixar outra pessoa sem tarja).")
    args.referencias = []
    if args.nao_tarjar:
        try:
            args.referencias = referencias_de_fotos(args.nao_tarjar)
        except Exception as e:
            sys.exit(f"Erro nas fotos de referência: {e}")
        print(f"Exceção: {len(args.referencias)} foto(s) de referência carregada(s). "
              "Esse rosto não será tarjado quando reconhecido com segurança.")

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
    args.marca_opacidade = max(10, min(100, args.marca_opacidade))
    print(f"Efeito: {args.efeito} | forma: {args.forma} | áudio: {args.audio}"
          + (f' | marca d\'água: "{args.marca_texto}" ({args.marca_posicao}, {args.marca_tamanho})'
             if args.marca_texto.strip() else "") + "\n")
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
                  f"| sem nenhum efeito (revisar com atenção): {est['sem_efeito']}")
            if args.referencias:
                print(f"    Rosto escolhido deixado sem tarja em {est['quadros_com_excecao']} "
                      "quadro(s) (revisar com atenção)")
            print()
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
