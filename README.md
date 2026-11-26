# Tarjamento de rostos em vídeos

Script em Python que oculta automaticamente os rostos em todos os vídeos de uma pasta.
Foi feito para proteger a imagem de crianças e adolescentes em vídeos gravados em sala de aula
(art. 14 da LGPD e art. 17 do ECA), seguindo o *Guia técnico para tarjamento de rostos* da SME-Rio.

Usa o detector de rostos do [deface](https://github.com/ORB-HD/deface) (CenterFace) e o ffmpeg.
Tudo é software livre e roda localmente: nenhum vídeo é enviado para a internet.

## Instalação

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

O ffmpeg já vem junto com as dependências (`imageio-ffmpeg`), então não precisa instalar à parte.

## Uso pela janela (para qualquer pessoa)

Dê dois cliques em **`abrir_app.bat`**. Na janela que abrir:

1. Escolha a pasta com os vídeos originais e a pasta onde o resultado será salvo.
2. Escolha como esconder os rostos (tarja preta, quadradinhos ou desfoque) e o formato.
3. Escolha o que fazer com o som: remover, manter ou distorcer a voz.
4. Clique em **Tarjar vídeos** e acompanhe a barra de progresso.
5. Clique em **Abrir pasta de resultado** para ver os vídeos prontos.

A janela (`app_tarjamento.py`) é feita com Tkinter, que já vem com o Python, e roda só no computador.

## Uso pelo terminal

1. Copie os vídeos para a pasta `entrada/`. Não mova o original: trabalhe com uma cópia.
2. Rode o script:

```powershell
python tarjar_rostos.py
```

3. Os vídeos tratados ficam em `saida/`, junto com `registro_tarjamento.csv`.
   O nome indica o efeito usado: `aula_tarja.mp4`, `aula_mosaico.mp4`, `aula_blur_elipse.mp4` etc.

### Efeitos

| Comando | Resultado |
|---|---|
| `python tarjar_rostos.py` | Tarja preta retangular (**recomendado pelo guia**) |
| `python tarjar_rostos.py --efeito mosaico` | Quadradinhos (pixelização), considerado aceitável |
| `python tarjar_rostos.py --efeito blur` | Desfoque forte |
| `--forma elipse` | Aplica o efeito numa elipse em vez de um retângulo |

### Opções úteis

| Opção | Padrão | Para que serve |
|---|---|---|
| `--mask-scale` | 1.3 | Quanto a área tratada ultrapassa o rosto. Aumente (ex.: 1.5) se sobrarem bordas do rosto. |
| `--intensidade` | 8 | Mosaico: nº de quadradinhos no rosto (menos = mais forte). Blur: fator de redução (mais = mais forte). |
| `--thresh` | 0.2 | Sensibilidade. Valores menores detectam mais rostos e geram mais falsos positivos. |
| `--persistencia` | 0.3 | Segundos em que a tarja de um rosto é mantida quando ele some (giro de cabeça, borrão). |
| `--sem-reforco-bordas` | (reforço ligado) | Desliga a detecção extra de rostos cortados nas bordas. Fica ~2x mais rápido, porém menos seguro. |
| `--audio` | `remover` | `remover`, `manter` ou `distorcer` (veja abaixo). |
| `-o PASTA` | `saida/` | Pasta de saída. |

Também é possível apontar para outra pasta: `python tarjar_rostos.py "C:\videos" -o "C:\videos_tratados"`.

### Áudio

| Opção | O que acontece |
|---|---|
| `remover` (padrão) | O vídeo final fica sem som. É o mais seguro. |
| `manter` | O som original é mantido. Nomes de alunos falados continuam audíveis. |
| `distorcer` | A voz fica mais grave e com efeito de coro (várias vozes sobrepostas), com a mesma duração. **Não esconde nomes falados** e não impede totalmente o reconhecimento da voz. Se houver nomes, remova o áudio ou silencie esses trechos num editor. |

## O que o script faz

1. Detecta rostos em todos os quadros do vídeo.
2. **Reforço de bordas:** roda uma segunda detecção com uma moldura espelhada em volta do quadro.
   A metade visível de um rosto cortado pela borda é refletida e vira um rosto "inteiro", que o
   detector reconhece.
3. **Persistência por rosto:** quando um rosto some (giro de cabeça, borrão), a última posição dele
   continua coberta por até 0,3 s. Quando um rosto aparece, a tarja começa um pouco antes.
4. Aplica o efeito escolhido e mantém a resolução original.
5. Remove, mantém ou distorce o áudio e apaga **todos os metadados** (local, aparelho, data de gravação).
6. Registra no CSV: data, responsável, hashes do original e do resultado, parâmetros usados e
   campos para preencher a revisão e o prazo de eliminação do original.

## ⚠️ Limitações e cuidados

- **A detecção automática não é perfeita.** Ela pode falhar em rostos de perfil, cobertos,
  muito pequenos, ao fundo, borrados ou cortados pela borda do vídeo (o reforço de bordas reduz,
  mas não elimina, esse risco). **Todo vídeo precisa ser revisado quadro a quadro por uma
  segunda pessoa** antes de qualquer uso. No mpv, as teclas `,` e `.` voltam e avançam um quadro.
  Corrija as falhas manualmente no Kdenlive ou no Shotcut.
- O guia recomenda **tarja sólida**. Desfoque leve e mosaico fino podem ser parcialmente revertidos.
  Se usar blur ou mosaico, mantenha a intensidade alta.
- Tarjar o rosto não basta: confira também nomes em uniformes, crachás, cadernos e telas,
  além de reflexos e do contexto (escola, turma e data).
- **Nunca versione vídeos neste repositório.** O `.gitignore` bloqueia vídeos, imagens e CSVs.
- Dúvidas: Encarregado pelo Tratamento de Dados Pessoais da SME-Rio.
