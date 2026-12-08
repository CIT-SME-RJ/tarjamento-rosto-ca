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
4. (Opcional) Em **Escolher rosto...**, clique no rosto de quem **não** deve ser tarjado (veja
   [Rosto que não será tarjado](#rosto-que-não-será-tarjado)), ou em **Área sem tarja...**
   desenhe uma área em que nenhum rosto será tarjado (veja [Área sem tarja](#área-sem-tarja)).
   Se algum rosto ficou sem tarja num teste, use **Tarja manual...** (veja
   [Tarja manual](#tarja-manual)).
5. (Opcional) Escreva o texto da **marca d'água** e escolha posição, tamanho e opacidade.
   O botão **Ver prévia...** mostra como ela vai ficar.
6. Clique em **Tarjar vídeos** e acompanhe a barra de progresso.
7. Clique em **Abrir pasta de resultado** para ver os vídeos prontos.

A janela (`app_tarjamento.py`) é feita com Tkinter, que já vem com o Python, e roda só no computador.

## Executável (sem instalar Python)

Para usar em computadores sem Python, gere a versão executável:

1. Dê dois cliques em **`gerar_executavel.bat`**. Ele instala o PyInstaller no `.venv`, garante o
   modelo de reconhecimento facial e cria a pasta **`dist\Tarjamento`** (~340 MB).
2. Copie a pasta `dist\Tarjamento` **inteira** para o outro computador, de preferência por pen
   drive ou pasta da rede. Ela inclui o arquivo `COMO_USAR.txt`.
3. Lá, dê dois cliques em **`Tarjamento.exe`**.

O executável funciona sem internet: os modelos de detecção e de reconhecimento já vão dentro da
pasta. As pastas `entrada` e `saida` ficam ao lado do `.exe`. Como o programa não tem assinatura
digital, o Windows pode mostrar "O Windows protegeu o computador". Nesse caso, clique em
"Mais informações" e depois em "Executar assim mesmo". Se o antivírus bloquear, fale com a TI.

O `.exe` também aceita as mesmas opções do terminal, por exemplo
`Tarjamento.exe "C:\videos" -o "C:\videos_tratados" --efeito mosaico`.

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
| `--nao-tarjar FOTO...` | — | Foto(s) nítidas, de frente, de quem **não** deve ser tarjado (veja abaixo). |
| `--limiar-excecao` | 0.5 | Semelhança mínima para não tarjar. Maior = mais seguro. Mínimo permitido: 0.4. |
| `--marca-dagua TEXTO` | — | Escreve um texto sobre o vídeo (veja abaixo). |
| `--marca-posicao` | `inferior-direita` | Onde fica a marca d'água. |
| `--marca-tamanho` | `medio` | `pequeno`, `medio` ou `grande`. |
| `--marca-opacidade` | 70 | De 10 (quase transparente) a 100 (sólida). |
| `-o PASTA` | `saida/` | Pasta de saída. |

Também é possível apontar para outra pasta: `python tarjar_rostos.py "C:\videos" -o "C:\videos_tratados"`.

### Áudio

| Opção | O que acontece |
|---|---|
| `remover` (padrão) | O vídeo final fica sem som. É o mais seguro. |
| `manter` | O som original é mantido. Nomes de alunos falados continuam audíveis. |
| `distorcer` | A voz fica mais grave e com efeito de coro (várias vozes sobrepostas), com a mesma duração. **Não esconde nomes falados** e não impede totalmente o reconhecimento da voz. Se houver nomes, remova o áudio ou silencie esses trechos num editor. |

### Marca d'água

Escreve um texto em todos os quadros do vídeo, em branco com contorno preto (legível em fundo
claro ou escuro). O tamanho acompanha o vídeo, em pé ou deitado, e um texto longo diminui
sozinho para caber na largura.

```powershell
python tarjar_rostos.py --marca-dagua "Uso interno - SME-Rio" --marca-posicao superior-centro --marca-tamanho grande
```

Posições: `superior-esquerda`, `superior-centro`, `superior-direita`, `centro-esquerda`,
`centro`, `centro-direita`, `inferior-esquerda`, `inferior-centro` e `inferior-direita`.

Na diagonal:

- `diagonal`: um texto grande cruzando o vídeo de canto a canto. O tamanho define quanto da
  diagonal ele ocupa (pequeno 50%, médio 70%, grande 90%).
- `diagonal-repetida`: o texto repetido em faixas diagonais sobre o vídeo todo. O tamanho
  define a altura das letras.

Na diagonal, uma opacidade entre 30 e 40 costuma marcar bem sem atrapalhar a visão do vídeo.

```powershell
python tarjar_rostos.py --marca-dagua "USO INTERNO" --marca-posicao diagonal-repetida --marca-opacidade 35
```

A marca d'água não substitui a tarja e não deve conter nomes de alunos ou outros dados pessoais.
O texto usado fica registrado no CSV.

### Rosto que não será tarjado

É possível escolher o rosto de **um adulto que autorizou aparecer**, como a professora, para que
ele fique sem tarja. Na janela, use **Escolher rosto...** e clique no rosto dessa pessoa em
**vários momentos do vídeo**. No terminal, use `--nao-tarjar foto.jpg` (só reconhecimento).

Na janela de escolha:

- **Zoom:** use os botões **−** e **+** ou **Ctrl + roda do mouse**. Para mover a imagem
  ampliada, arraste com o botão direito ou use as barras de rolagem.
- **Cada clique é uma marcação:** o rosto clicado fica sem tarja em todo o trecho em que o
  programa consegue acompanhá-lo quadro a quadro **sem dúvida**, para trás e para frente.
  Quando outro rosto chega perto, a imagem treme ou o detector perde o rosto, o trecho acaba e
  o rosto volta a ser tarjado até o próximo trecho marcado. Por isso, clique na pessoa em
  vários momentos. As marcações do quadro atual aparecem com moldura azul.
- **Moldura verde:** rosto nítido. Além da marcação, ele vira referência para o reconhecimento
  facial, que libera a pessoa também em outros trechos (veja abaixo).
- **Moldura cinza tracejada:** rosto pequeno, borrado ou na borda (por exemplo, em vídeo de
  baixa qualidade). Vale só a marcação manual: não há reconhecimento. **Use o zoom para ter
  certeza de que clicou na pessoa certa**, porque o programa não tem como conferir.

Num teste com vídeo de 240 pixels de largura e rostos de ~22 pixels, 4 cliques na mesma pessoa
liberaram 223 quadros, e todos os rostos liberados eram dela. Nenhuma trilha trocou de pessoa no
caminho. Com mais cliques, mais trechos são liberados.

Como funciona o reconhecimento (rostos verdes): um modelo de reconhecimento facial (SFace, do
OpenCV) compara cada rosto do vídeo com o escolhido, e cada rosto é **acompanhado quadro a
quadro** (sem internet, sem serviço externo). A regra é **"na dúvida, tarja"**:

1. **Reconhecimento:** um trecho só é liberado se, em pelo menos 3 quadros, o rosto estiver
   nítido e inteiro e for muito parecido com a referência (semelhança ≥ 0,5).
2. **Acompanhamento:** a partir desses quadros, a liberação segue o mesmo rosto (por até 2 s)
   quando ele vira de lado, borra ou encosta na borda, **desde que a ligação entre quadros
   vizinhos seja inequívoca**. Se outro rosto se aproxima ou cruza, o tamanho muda bruscamente
   ou o detector perde o rosto e ele reaparece em outro ponto, o acompanhamento é interrompido.
3. **Corte:** se no caminho aparece um rosto nítido que não se parece com a pessoa (um quadro com
   semelhança < 0,15, ou dois seguidos < 0,25), o acompanhamento é cortado ali.
4. **Rostos pequenos** (no fundo da sala) nunca são liberados pelo reconhecimento; só por
   marcação manual.

Mesmo assim, a pessoa escolhida pode ganhar tarja em alguns momentos (mão no rosto, giro rápido,
quando passa perto de outra pessoa). É o lado seguro do erro.

Cuidados:

- **Dado biométrico (LGPD, art. 11):** a "assinatura" do rosto fica só na memória e nunca é salva
  em arquivo. Ainda assim, tenha a concordância da pessoa e, na dúvida, consulte o Encarregado de
  Dados.
- **Teste antes com vídeos reais de sala de aula.** Modelos de reconhecimento costumam ser menos
  precisos com rostos de crianças.
- Escolha referências **nítidas e de frente**. Cada referência a mais aumenta um pouco a chance
  de outra pessoa parecer semelhante. Nos testes, com 4 referências, outros adultos chegaram a
  0,41 de semelhança (abaixo do limite de 0,5, mas mais perto).
- Na revisão, confira com atenção os trechos em que a pessoa escolhida aparece perto de crianças.
  O CSV registra quando a exceção foi usada, com quantas referências e marcações manuais.
- **Marcação manual:** quem decide quem é a pessoa é quem clica. Um clique no rosto errado
  deixa sem tarja o rosto errado. Confira as miniaturas antes de concluir.
- O modelo (~37 MB) é baixado automaticamente na primeira vez para a pasta `modelos/`, que não
  vai para o repositório. O script confere a integridade do arquivo (hash SHA-256).

### Área sem tarja

Outra forma de deixar alguém sem tarja: em vez de escolher o rosto, **desenhar a área do vídeo**
em que ele aparece. **Nenhum rosto com o centro dentro da área é tarjado**, no período escolhido.
Não há reconhecimento facial nem acompanhamento: vale a área e o período.

Na janela, clique em **Área sem tarja...** e:

1. **Desenhe a área** segurando o botão esquerdo do mouse, como um laço. Ao soltar, a área é
   criada e vale para o vídeo todo.
2. **Defina o período:** mova o controle de tempo e clique em **Começa aqui** e **Termina aqui**.
3. **Confira:** em cada momento, os rostos com moldura **verde** ficarão sem tarja e os com
   moldura **vermelha** serão tarjados. Áreas fora do período aparecem tracejadas.
4. Crie quantas áreas precisar (por exemplo, uma para cada trecho). Para apagar uma área,
   selecione-a na lista e clique em **Remover área**.

Funciona melhor com **câmera parada** (tripé), como a mesa da professora numa gravação de aula.
Se a câmera se mexe, a pessoa sai da área: use áreas com períodos curtos.

**Cuidado:** qualquer rosto dentro da área fica sem tarja, **inclusive o de uma criança que
passar por ali**. Desenhe a área justa e confira esses trechos na revisão. O CSV registra quantas
áreas foram usadas e em quantos quadros algum rosto ficou livre por estar dentro delas.

## Tarja manual

O detector pode não encontrar alguns rostos, principalmente **de perfil, de óculos, cobertos
ou borrados**, e eles ficam sem tarja por alguns segundos. Para esses casos, desenhe um
**retângulo que sempre recebe o efeito** (tarja, mosaico ou desfoque, o mesmo do resto do
vídeo), haja rosto detectado ou não. É totalmente manual: nada de reconhecimento facial.

Abra o vídeo **original** (não o já tarjado) e, na janela, clique em **Tarja manual...**:

1. Vá até o momento em que o rosto aparece sem tarja. Rostos com **moldura cinza tracejada**
   o programa já encontra e vai tarjar. O rosto **sem moldura** é o que precisa de tarja manual.
2. **Desenhe o retângulo** sobre o rosto, arrastando com o botão esquerdo do mouse.
3. **Defina o período** com **Começa aqui** e **Termina aqui**. Por padrão, o retângulo vale
   para o vídeo todo.
4. Se a pessoa se mexe nesse período, faça um retângulo um pouco maior ou vários retângulos em
   sequência, cada um com o seu período.

Tudo é processado numa passada só, junto com a exceção e a área sem tarja. Não processe o vídeo
já tarjado de novo: a imagem perderia qualidade e a voz seria distorcida duas vezes. O CSV
registra quantos retângulos foram usados e em quantos quadros.

## O que o script faz

1. Detecta rostos em todos os quadros do vídeo.
2. **Reforço de bordas:** roda uma segunda detecção com uma moldura espelhada em volta do quadro.
   A metade visível de um rosto cortado pela borda é refletida e vira um rosto "inteiro", que o
   detector reconhece.
3. **Persistência por rosto:** quando um rosto some (giro de cabeça, borrão), a última posição dele
   continua coberta por até 0,3 s. Quando um rosto aparece, a tarja começa um pouco antes.
4. Se houver um rosto escolhido para não tarjar, deixa esse rosto livre quando reconhecido com segurança.
5. Aplica o efeito escolhido (e a marca d'água, se houver) e mantém a resolução original.
6. Remove, mantém ou distorce o áudio e apaga **todos os metadados** (local, aparelho, data de gravação).
7. Registra no CSV: data, responsável, hashes do original e do resultado, parâmetros usados e
   campos para preencher a revisão e o prazo de eliminação do original.

## ⚠️ Limitações e cuidados

- **A detecção automática não é perfeita.** Ela pode falhar em rostos de perfil, cobertos,
  muito pequenos, ao fundo, borrados ou cortados pela borda do vídeo (o reforço de bordas reduz,
  mas não elimina, esse risco). **Todo vídeo precisa ser revisado quadro a quadro por uma
  segunda pessoa** antes de qualquer uso. No mpv, as teclas `,` e `.` voltam e avançam um quadro.
  Corrija as falhas manualmente no Kdenlive ou no Shotcut.
- **Vídeo de baixa qualidade:** num teste com um vídeo reduzido para 240 pixels de largura, os
  rostos principais continuaram cobertos. As falhas se concentraram nos trechos com a câmera em
  movimento rápido e em rostos de perfil. Ampliar o vídeo ou aumentar a sensibilidade não
  melhorou o resultado e espalhou tarjas por objetos. Nesses vídeos, a revisão manual é ainda
  mais importante.
- O guia recomenda **tarja sólida**. Desfoque leve e mosaico fino podem ser parcialmente revertidos.
  Se usar blur ou mosaico, mantenha a intensidade alta.
- Tarjar o rosto não basta: confira também nomes em uniformes, crachás, cadernos e telas,
  além de reflexos e do contexto (escola, turma e data).
- **Nunca versione vídeos neste repositório.** O `.gitignore` bloqueia vídeos, imagens e CSVs.
- Dúvidas: Encarregado pelo Tratamento de Dados Pessoais da SME-Rio.
