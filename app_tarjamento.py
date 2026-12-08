"""
Interface gráfica (Tkinter) para o tarjamento de rostos.

Para abrir: dê dois cliques em "abrir_app.bat" ou rode
    python app_tarjamento.py

Tudo roda localmente no computador; nenhum vídeo é enviado para a internet.
"""

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from types import SimpleNamespace

import tarjar_rostos as tr

PASTA_APP = tr.PASTA_SCRIPT  # pasta do script ou do .exe

DESCRICAO_EFEITO = {
    "tarja": "Retângulo preto sobre o rosto. É o mais seguro e o recomendado pelo guia da SME.",
    "mosaico": "Quadradinhos (pixelização). Aceitável, desde que os blocos sejam grandes.",
    "blur": "Desfoque forte. Use intensidade alta: desfoque leve pode ser revertido.",
}
POSICOES_MARCA = {  # rótulo na tela -> valor do script
    "Em cima, à esquerda": "superior-esquerda", "Em cima, no centro": "superior-centro",
    "Em cima, à direita": "superior-direita", "No meio, à esquerda": "centro-esquerda",
    "No centro": "centro", "No meio, à direita": "centro-direita",
    "Embaixo, à esquerda": "inferior-esquerda", "Embaixo, no centro": "inferior-centro",
    "Embaixo, à direita": "inferior-direita",
    "Na diagonal (um texto grande)": "diagonal",
    "Na diagonal, repetido no vídeo todo": "diagonal-repetida",
}
TAMANHOS_MARCA = {"Pequeno": "pequeno", "Médio": "medio", "Grande": "grande"}
DESCRICAO_AUDIO = {
    "remover": "O vídeo final fica sem som. É o mais seguro.",
    "manter": "Mantém o som original. Atenção: nomes de alunos falados ficarão audíveis.",
    "distorcer": "Deixa a voz mais grave e com efeito de coro (várias vozes sobrepostas). Atenção: NÃO esconde nomes falados "
                 "e não impede totalmente o reconhecimento da voz.",
}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Tarjamento de rostos em vídeos")
        self.minsize(640, 640)
        self.fila = queue.Queue()
        self.rodando = False

        self.var_entrada = tk.StringVar(value=str(PASTA_APP / "entrada"))
        self.var_saida = tk.StringVar(value=str(PASTA_APP / "saida"))
        self.var_efeito = tk.StringVar(value="tarja")
        self.var_forma = tk.StringVar(value="retangulo")
        self.var_intensidade = tk.IntVar(value=8)
        self.var_audio = tk.StringVar(value="remover")
        self.var_margem = tk.DoubleVar(value=1.3)
        self.var_sobrescrever = tk.BooleanVar(value=False)
        self.var_bordas = tk.BooleanVar(value=True)
        self.var_marca = tk.StringVar(value="")
        self.var_marca_pos = tk.StringVar(value="Embaixo, à direita")
        self.var_marca_tam = tk.StringVar(value="Médio")
        self.var_marca_op = tk.IntVar(value=70)
        self.referencias = []  # assinaturas do rosto a não tarjar (só em memória)
        self.miniaturas_ref = []  # recortes dos rostos escolhidos, para mostrar (só em memória)
        self.marcacoes = {}  # vídeo -> [(quadro, caixa)]: cliques no rosto a não tarjar
        self.areas = {}  # vídeo -> [{"pontos", "inicio", "fim"}]: áreas sem tarja (laço)
        self.tarjas = {}  # vídeo -> [{"caixa", "inicio", "fim"}]: retângulos sempre tarjados
        self.reconhecedor = None
        self.detector_escolha = None

        self._montar_tela()
        self._atualizar_opcoes()
        self.after(100, self._ler_fila)

    # ------------------------------------------------------------------ tela

    def _montar_tela(self):
        pad = {"padx": 10, "pady": 4}
        raiz = ttk.Frame(self, padding=10)
        raiz.pack(fill="both", expand=True)
        raiz.columnconfigure(0, weight=1)

        # Pastas
        f = ttk.LabelFrame(raiz, text="1. Pastas", padding=8)
        f.grid(row=0, column=0, sticky="ew", **pad)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Vídeos originais:").grid(row=0, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.var_entrada).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(f, text="Escolher...", command=lambda: self._escolher(self.var_entrada)
                   ).grid(row=0, column=2)
        ttk.Label(f, text="Salvar resultado em:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(f, textvariable=self.var_saida).grid(row=1, column=1, sticky="ew", padx=6,
                                                       pady=(6, 0))
        ttk.Button(f, text="Escolher...", command=lambda: self._escolher(self.var_saida)
                   ).grid(row=1, column=2, pady=(6, 0))

        # Efeito
        f = ttk.LabelFrame(raiz, text="2. Como esconder os rostos", padding=8)
        f.grid(row=1, column=0, sticky="ew", **pad)
        f.columnconfigure(1, weight=1)
        linha = ttk.Frame(f)
        linha.grid(row=0, column=0, columnspan=2, sticky="w")
        for valor, texto in (("tarja", "Tarja preta (recomendado)"),
                             ("mosaico", "Quadradinhos (mosaico)"),
                             ("blur", "Desfoque (blur)")):
            ttk.Radiobutton(linha, text=texto, value=valor, variable=self.var_efeito,
                            command=self._atualizar_opcoes).pack(side="left", padx=(0, 12))
        self.lbl_efeito = ttk.Label(f, foreground="#555", wraplength=580)
        self.lbl_efeito.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 6))

        ttk.Label(f, text="Formato:").grid(row=2, column=0, sticky="w")
        linha = ttk.Frame(f)
        linha.grid(row=2, column=1, sticky="w")
        ttk.Radiobutton(linha, text="Retângulo", value="retangulo",
                        variable=self.var_forma).pack(side="left", padx=(0, 12))
        ttk.Radiobutton(linha, text="Elipse (oval)", value="elipse",
                        variable=self.var_forma).pack(side="left")

        ttk.Label(f, text="Intensidade:").grid(row=3, column=0, sticky="w", pady=(6, 0))
        linha = ttk.Frame(f)
        linha.grid(row=3, column=1, sticky="ew", pady=(6, 0))
        self.escala_intensidade = ttk.Scale(linha, from_=3, to=20, variable=self.var_intensidade,
                                            command=lambda _v: self._atualizar_opcoes())
        self.escala_intensidade.pack(side="left", fill="x", expand=True)
        self.lbl_intensidade = ttk.Label(linha, width=34)
        self.lbl_intensidade.pack(side="left", padx=6)

        ttk.Label(f, text="Margem ao redor:").grid(row=4, column=0, sticky="w", pady=(6, 0))
        linha = ttk.Frame(f)
        linha.grid(row=4, column=1, sticky="ew", pady=(6, 0))
        ttk.Scale(linha, from_=1.0, to=2.0, variable=self.var_margem,
                  command=lambda _v: self._atualizar_opcoes()).pack(side="left", fill="x",
                                                                    expand=True)
        self.lbl_margem = ttk.Label(linha, width=34)
        self.lbl_margem.pack(side="left", padx=6)

        ttk.Checkbutton(f, variable=self.var_bordas,
                        text="Reforçar detecção de rostos cortados nas bordas do vídeo "
                             "(recomendado; deixa o processamento mais lento)"
                        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))

        # Áudio
        f = ttk.LabelFrame(raiz, text="3. Som do vídeo", padding=8)
        f.grid(row=2, column=0, sticky="ew", **pad)
        linha = ttk.Frame(f)
        linha.pack(anchor="w")
        for valor, texto in (("remover", "Remover (recomendado)"),
                             ("manter", "Manter original"),
                             ("distorcer", "Distorcer a voz")):
            ttk.Radiobutton(linha, text=texto, value=valor, variable=self.var_audio,
                            command=self._atualizar_opcoes).pack(side="left", padx=(0, 12))
        self.lbl_audio = ttk.Label(f, foreground="#555", wraplength=580)
        self.lbl_audio.pack(anchor="w", pady=(4, 0))

        # Exceção: rosto que não será tarjado
        f = ttk.LabelFrame(raiz, text="4. Ajustes manuais (opcional)", padding=8)
        f.grid(row=3, column=0, sticky="ew", **pad)
        f.columnconfigure(0, weight=1)
        self.lbl_excecao = ttk.Label(f, wraplength=420)
        self.lbl_excecao.grid(row=0, column=0, sticky="w")
        ttk.Button(f, text="Escolher rosto...", command=self._abrir_escolha
                   ).grid(row=0, column=1, padx=(6, 0))
        ttk.Button(f, text="Área sem tarja...", command=self._abrir_area
                   ).grid(row=0, column=2, padx=(6, 0))
        ttk.Button(f, text="Limpar", command=self._limpar_referencias
                   ).grid(row=0, column=3, padx=(6, 0))
        ttk.Label(f, foreground="#555", wraplength=580,
                  text="Use só para adultos que autorizaram aparecer (ex.: a professora). "
                       "Escolher rosto: o programa acompanha a pessoa. Área sem tarja: "
                       "nenhum rosto dentro da área desenhada é tarjado."
                  ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Separator(f).grid(row=2, column=0, columnspan=4, sticky="ew", pady=6)
        self.lbl_tarja = ttk.Label(f, wraplength=420)
        self.lbl_tarja.grid(row=3, column=0, sticky="w")
        ttk.Button(f, text="Tarja manual...", command=self._abrir_tarja
                   ).grid(row=3, column=1, columnspan=2, sticky="ew", padx=(6, 0))
        ttk.Label(f, foreground="#555", wraplength=580,
                  text="Algum rosto ficou sem tarja (ex.: de perfil)? Desenhe um retângulo "
                       "sobre ele: o retângulo recebe o efeito no período escolhido, "
                       "mesmo que o programa não encontre o rosto."
                  ).grid(row=4, column=0, columnspan=4, sticky="w", pady=(4, 0))
        self._atualizar_excecao()
        self._atualizar_tarja()

        # Marca d'água
        f = ttk.LabelFrame(raiz, text="5. Marca d'água em texto (opcional)", padding=8)
        f.grid(row=4, column=0, sticky="ew", **pad)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Texto:").grid(row=0, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.var_marca).grid(row=0, column=1, columnspan=5,
                                                       sticky="ew", padx=6)
        linha = ttk.Frame(f)
        linha.grid(row=1, column=0, columnspan=6, sticky="w", pady=(6, 0))
        ttk.Label(linha, text="Posição:").pack(side="left")
        ttk.Combobox(linha, textvariable=self.var_marca_pos, state="readonly", width=32,
                     values=list(POSICOES_MARCA)).pack(side="left", padx=(4, 12))
        ttk.Label(linha, text="Tamanho:").pack(side="left")
        ttk.Combobox(linha, textvariable=self.var_marca_tam, state="readonly", width=8,
                     values=list(TAMANHOS_MARCA)).pack(side="left", padx=(4, 12))
        ttk.Label(linha, text="Opacidade (%):").pack(side="left")
        ttk.Spinbox(linha, from_=10, to=100, increment=10, width=5, state="readonly",
                    textvariable=self.var_marca_op).pack(side="left", padx=(4, 12))
        ttk.Button(linha, text="Ver prévia...", command=self._previa_marca).pack(side="left")
        ttk.Label(f, foreground="#555", wraplength=580,
                  text="Deixe o texto em branco para não usar. Não escreva nomes de alunos "
                       "nem da escola na marca d'água."
                  ).grid(row=2, column=0, columnspan=6, sticky="w", pady=(4, 0))

        # Execução
        f = ttk.Frame(raiz)
        f.grid(row=5, column=0, sticky="ew", **pad)
        f.columnconfigure(0, weight=1)
        ttk.Checkbutton(f, text="Refazer vídeos que já foram tratados",
                        variable=self.var_sobrescrever).grid(row=0, column=0, sticky="w")
        self.btn_iniciar = ttk.Button(f, text="Tarjar vídeos", command=self._iniciar)
        self.btn_iniciar.grid(row=0, column=1, sticky="e")
        self.btn_abrir = ttk.Button(f, text="Abrir pasta de resultado", command=self._abrir_saida)
        self.btn_abrir.grid(row=0, column=2, sticky="e", padx=(6, 0))

        self.barra = ttk.Progressbar(raiz, maximum=1000)
        self.barra.grid(row=6, column=0, sticky="ew", **pad)
        self.lbl_status = ttk.Label(raiz, text="Pronto.")
        self.lbl_status.grid(row=7, column=0, sticky="w", **pad)

        self.log = tk.Text(raiz, height=4, state="disabled", wrap="word")
        self.log.grid(row=8, column=0, sticky="nsew", **pad)
        raiz.rowconfigure(8, weight=1)

        ttk.Label(raiz, wraplength=600, foreground="#a33",
                  text="Lembrete: a detecção automática pode falhar. Uma segunda pessoa deve "
                       "revisar o vídeo quadro a quadro antes de qualquer uso."
                  ).grid(row=9, column=0, sticky="w", **pad)

    # ------------------------------------------------------------------ marca d'água

    def _opcoes_marca(self) -> dict:
        return {"marca_texto": self.var_marca.get().strip(),
                "marca_posicao": POSICOES_MARCA[self.var_marca_pos.get()],
                "marca_tamanho": TAMANHOS_MARCA[self.var_marca_tam.get()],
                "marca_opacidade": int(self.var_marca_op.get())}

    def _previa_marca(self):
        """Mostra a marca d'água sobre um quadro preto do tamanho do primeiro vídeo
        (sem imagem do vídeo, para não exibir rostos sem tarja)."""
        from PIL import Image, ImageTk
        op = self._opcoes_marca()
        if not op["marca_texto"]:
            messagebox.showinfo("Marca d'água", "Escreva o texto da marca d'água primeiro.")
            return
        larg, alt = 1280, 720
        pasta = Path(self.var_entrada.get())
        videos = sorted(v for v in pasta.iterdir()
                        if v.is_file() and v.suffix.lower() in tr.EXTENSOES_VIDEO)             if pasta.is_dir() else []
        if videos:
            try:
                leitor = tr.imageio.get_reader(str(videos[0]))
                larg, alt = leitor.get_meta_data()["size"]
                leitor.close()
            except Exception:
                pass
        quadro = tr.np.full((alt, larg, 3), 90, dtype=tr.np.uint8)
        tr.aplicar_marca(quadro, tr.preparar_marca(op["marca_texto"], larg, alt,
                                                   op["marca_posicao"], op["marca_tamanho"],
                                                   op["marca_opacidade"]))
        escala = min(480 / larg, 480 / alt)
        img = Image.fromarray(quadro).resize((int(larg * escala), int(alt * escala)))
        janela = tk.Toplevel(self)
        janela.title("Prévia da marca d'água")
        janela.transient(self)
        foto = ImageTk.PhotoImage(img)
        rotulo = ttk.Label(janela, image=foto)
        rotulo.image = foto
        rotulo.pack(padx=8, pady=8)
        ttk.Label(janela, foreground="#555",
                  text=f"Formato do vídeo: {larg} x {alt}. O fundo cinza representa o vídeo."
                  ).pack(padx=8, pady=(0, 8))

    # ------------------------------------------------------------------ exceção

    def _total_marcacoes(self) -> int:
        return sum(len(v) for v in self.marcacoes.values())

    def _total_areas(self) -> int:
        return sum(len(v) for v in self.areas.values())

    def _atualizar_excecao(self):
        n, a = self._total_marcacoes(), self._total_areas()
        if n or a:
            partes = []
            if n:
                partes.append(f"rosto marcado em {n} momento(s)")
            if a:
                partes.append(f"{a} área(s) sem tarja")
            self.lbl_excecao.config(foreground="#a60",
                                    text=(", ".join(partes) + ".").capitalize())
        else:
            self.lbl_excecao.config(foreground="#555",
                                    text="Nenhum rosto escolhido: todos os rostos serão tarjados.")

    def _total_tarjas(self) -> int:
        return sum(len(v) for v in self.tarjas.values())

    def _atualizar_tarja(self):
        n = self._total_tarjas()
        self.lbl_tarja.config(
            foreground="#06c" if n else "#555",
            text=f"{n} retângulo(s) de tarja manual." if n else "Nenhuma tarja manual.")

    def _limpar_referencias(self):
        self.referencias.clear()  # assinaturas biométricas: só em memória, descartadas aqui
        self.miniaturas_ref.clear()
        self.marcacoes.clear()
        self.areas.clear()
        self._atualizar_excecao()

    def _abrir_escolha(self):
        if self.rodando:
            return
        pasta = Path(self.var_entrada.get())
        videos = sorted(v for v in pasta.iterdir()
                        if v.is_file() and v.suffix.lower() in tr.EXTENSOES_VIDEO) \
            if pasta.is_dir() else []
        if not videos:
            messagebox.showwarning("Nenhum vídeo",
                                   "Escolha primeiro a pasta com os vídeos originais.")
            return
        if self._total_marcacoes():
            resp = messagebox.askyesnocancel(
                "Rosto já escolhido",
                f"O rosto já foi marcado em {self._total_marcacoes()} momento(s).\n\n"
                "Sim: marcar mais momentos da MESMA pessoa.\n"
                "Não: trocar de pessoa (apaga as marcações anteriores).\n\n"
                "Atenção: todas as imagens escolhidas ficam sem tarja. Se misturar duas "
                "pessoas, as duas ficam sem tarja.")
            if resp is None:
                return
            if resp is False:
                self._limpar_referencias()
        try:
            self.config(cursor="watch")
            self.update()
            if self.reconhecedor is None:
                if not tr.ARQUIVO_MODELO_RECONHECIMENTO.exists():
                    self.lbl_status.config(text="Baixando modelo de reconhecimento facial "
                                                "(só na primeira vez, ~37 MB)...")
                    self.update()
                self.reconhecedor = tr.obter_reconhecedor()
                self.detector_escolha = tr.CenterFace(in_shape=None, backend="auto")
        except Exception as e:
            messagebox.showerror("Erro", f"Não foi possível carregar o reconhecimento facial:\n{e}")
            return
        finally:
            self.config(cursor="")
            self.lbl_status.config(text="Pronto.")
        JanelaEscolha(self, videos)

    def _abrir_area(self, janela=None):
        if self.rodando:
            return
        pasta = Path(self.var_entrada.get())
        videos = sorted(v for v in pasta.iterdir()
                        if v.is_file() and v.suffix.lower() in tr.EXTENSOES_VIDEO) \
            if pasta.is_dir() else []
        if not videos:
            messagebox.showwarning("Nenhum vídeo",
                                   "Escolha primeiro a pasta com os vídeos originais.")
            return
        if self.detector_escolha is None:
            self.detector_escolha = tr.CenterFace(in_shape=None, backend="auto")
        (janela or JanelaArea)(self, videos)

    def _abrir_tarja(self):
        self._abrir_area(JanelaTarja)

    def _atualizar_opcoes(self):
        efeito = self.var_efeito.get()
        self.lbl_efeito.config(text=DESCRICAO_EFEITO[efeito])
        self.lbl_audio.config(text=DESCRICAO_AUDIO[self.var_audio.get()],
                              foreground="#555" if self.var_audio.get() == "remover" else "#a60")
        valor = int(round(self.var_intensidade.get()))
        if efeito == "tarja":
            self.escala_intensidade.state(["disabled"])
            self.lbl_intensidade.config(text="(não se aplica à tarja preta)")
        else:
            self.escala_intensidade.state(["!disabled"])
            if efeito == "mosaico":
                self.lbl_intensidade.config(text=f"{valor} quadradinhos (menos = mais forte)")
            else:
                self.lbl_intensidade.config(text=f"{valor} (mais = mais forte)")
        self.lbl_margem.config(text=f"{self.var_margem.get():.1f}x o tamanho do rosto")

    def _escolher(self, var):
        pasta = filedialog.askdirectory(initialdir=var.get() or str(PASTA_APP))
        if pasta:
            var.set(os.path.normpath(pasta))

    def _abrir_saida(self):
        pasta = Path(self.var_saida.get())
        if pasta.is_dir():
            os.startfile(pasta)
        else:
            messagebox.showinfo("Pasta não encontrada", "A pasta de resultado ainda não existe.")

    def _escrever(self, texto):
        self.log.config(state="normal")
        self.log.insert("end", texto + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    # ------------------------------------------------------------------ execução

    def _iniciar(self):
        if self.rodando:
            return
        pasta_in = Path(self.var_entrada.get())
        pasta_out = Path(self.var_saida.get())
        if not pasta_in.is_dir():
            messagebox.showerror("Pasta inválida", "Escolha a pasta com os vídeos originais.")
            return
        if pasta_in.resolve() == pasta_out.resolve():
            messagebox.showerror("Pastas iguais",
                                 "A pasta de resultado deve ser diferente da pasta dos originais.")
            return
        videos = sorted(v for v in pasta_in.iterdir()
                        if v.is_file() and v.suffix.lower() in tr.EXTENSOES_VIDEO)
        if not videos:
            messagebox.showwarning("Nenhum vídeo", f"Nenhum vídeo encontrado em:\n{pasta_in}")
            return
        if self.var_audio.get() in ("manter", "distorcer") and not messagebox.askyesno(
                "Confirmar áudio",
                DESCRICAO_AUDIO[self.var_audio.get()] + "\n\nDeseja continuar mesmo assim?"):
            return

        efeito = self.var_efeito.get()
        args = SimpleNamespace(
            efeito=efeito,
            forma=self.var_forma.get(),
            intensidade=int(round(self.var_intensidade.get())) if efeito != "tarja" else 0,
            mask_scale=round(self.var_margem.get(), 2),
            thresh=0.2,
            reforco_bordas=self.var_bordas.get(),
            persistencia=0.3,
            audio=self.var_audio.get(),
            referencias=list(self.referencias),
            marcacoes={v: list(m) for v, m in self.marcacoes.items()},
            areas={v: [dict(a) for a in lista] for v, lista in self.areas.items() if lista},
            tarjas={v: [dict(t) for t in lista] for v, lista in self.tarjas.items() if lista},
            limiar_excecao=tr.LIMIAR_EXCECAO,
            **self._opcoes_marca(),
        )
        if (args.referencias or args.marcacoes) and not messagebox.askyesno(
                "Confirmar rosto sem tarja",
                "O rosto escolhido ficará SEM tarja nos trechos em que o programa o "
                "acompanhar sem dúvida.\n\n"
                "- Confirme que essa pessoa é adulta e autorizou aparecer.\n"
                "- Na revisão, confira com atenção os trechos em que ela aparece perto "
                "de crianças.\n\nDeseja continuar?"):
            return
        if args.areas and not messagebox.askyesno(
                "Confirmar área sem tarja",
                f"{self._total_areas()} área(s) sem tarja: QUALQUER rosto dentro dessas áreas "
                "ficará sem tarja no período escolhido, inclusive o de uma criança que "
                "passar por ali.\n\nNa revisão, confira com atenção esses trechos.\n\n"
                "Deseja continuar?", icon="warning"):
            return
        self.rodando = True
        self.btn_iniciar.state(["disabled"])
        self.barra["value"] = 0
        self._escrever(f"Iniciando: {len(videos)} vídeo(s) | efeito: {efeito} | "
                       f"áudio: {args.audio}")
        threading.Thread(target=self._trabalhar,
                         args=(videos, pasta_out, args, self.var_sobrescrever.get()),
                         daemon=True).start()

    def _trabalhar(self, videos, pasta_out, args, sobrescrever):
        """Roda em segundo plano; só conversa com a tela pela fila."""
        n = len(videos)
        ok, falhas, pulados = 0, [], 0
        for idx, video in enumerate(videos):
            destino = pasta_out / tr.nome_saida(video, args)
            if destino.exists() and not sobrescrever:
                self.fila.put(("log", f"Pulando (já existe): {destino.name}"))
                pulados += 1
                continue
            self.fila.put(("log", f"[{idx + 1}/{n}] {video.name}"))

            def progresso(etapa, atual, total, idx=idx):
                parcial = (atual / total) if total else 0
                fase = 0 if etapa.startswith("Detect") else 1
                geral = (idx + (fase + parcial) / 2) / n
                self.fila.put(("progresso", geral,
                               f"Vídeo {idx + 1}/{n} - {etapa}: {int(parcial * 100)}%"))

            try:
                r = tr.tratar_e_registrar(video, pasta_out, args, progresso)
                aviso = (f"  ATENÇÃO: {r['sem_efeito']} quadro(s) sem nenhuma tarja"
                         if r["sem_efeito"] else "  Todos os quadros com efeito")
                if args.referencias or args.marcacoes:
                    aviso += (f"\n  Rosto escolhido deixado sem tarja em "
                              f"{r['quadros_com_excecao']} quadro(s)")
                if r.get("areas"):
                    aviso += (f"\n  Rosto(s) dentro da área sem tarja em "
                              f"{r['quadros_com_area']} quadro(s)")
                if r.get("tarjas"):
                    aviso += (f"\n  Tarja manual aplicada em "
                              f"{r['quadros_com_tarja_manual']} quadro(s)")
                if r.get("marcacoes_encontradas", 0) < r.get("marcacoes", 0):
                    aviso += (f"\n  {r['marcacoes'] - r['marcacoes_encontradas']} marcação(ões) "
                              "não encontrada(s) no processamento (rosto tarjado nesses trechos)")
                self.fila.put(("log", f"  OK -> {r['arquivo'].name}\n{aviso}"))
                ok += 1
            except Exception as e:
                self.fila.put(("log", f"  ERRO: {e}"))
                falhas.append(video.name)
        self.fila.put(("fim", ok, falhas, pulados))

    def _ler_fila(self):
        try:
            while True:
                msg = self.fila.get_nowait()
                if msg[0] == "log":
                    self._escrever(msg[1])
                elif msg[0] == "progresso":
                    self.barra["value"] = msg[1] * 1000
                    self.lbl_status.config(text=msg[2])
                elif msg[0] == "fim":
                    _, ok, falhas, pulados = msg
                    self.rodando = False
                    self.btn_iniciar.state(["!disabled"])
                    self.barra["value"] = 1000
                    resumo = f"Concluído: {ok} tratado(s), {len(falhas)} falha(s)"
                    if pulados:
                        resumo += f", {pulados} já existiam"
                    self.lbl_status.config(text=resumo + ".")
                    self._escrever(resumo + ".")
                    messagebox.showinfo(
                        "Concluído",
                        resumo + ".\n\nOs vídeos e o registro (registro_tarjamento.csv) estão "
                        "na pasta de resultado.\n\nAntes de usar, peça a uma segunda pessoa "
                        "para revisar o vídeo quadro a quadro.")
        except queue.Empty:
            pass
        self.after(100, self._ler_fila)


# abaixo disso, o rosto clicado provavelmente é de outra pessoa (pede confirmação)
SEMELHANCA_MESMA_PESSOA = 0.4


class JanelaEscolha(tk.Toplevel):
    """Mostra um quadro do vídeo com os rostos detectados; clicar num rosto o escolhe."""

    LARG_MAX, ALT_MAX = 640, 480  # tamanho inicial da área do vídeo
    TITULO = "Escolher rosto que NÃO será tarjado"

    def __init__(self, app: App, videos: list):
        super().__init__(app)
        self.app = app
        self.title(self.TITULO)
        self.transient(app)
        self.grab_set()
        self.videos = videos
        self.leitor = None
        self.rostos = []
        self.escala = 1.0
        self.zoom = 1.0
        self.miniaturas = []  # mantém referência das imagens (senão o Tk as descarta)
        self.avisou_manual = False

        f = ttk.Frame(self, padding=8)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        f.rowconfigure(3, weight=1)
        ttk.Label(f, text="Vídeo:").grid(row=0, column=0, sticky="w")
        self.var_video = tk.StringVar(value=videos[0].name)
        cb = ttk.Combobox(f, textvariable=self.var_video, state="readonly", width=48,
                          values=[v.name for v in videos])
        cb.grid(row=0, column=1, sticky="ew", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda _e: self._abrir_video())

        ttk.Label(f, text="Momento:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        linha = ttk.Frame(f)
        linha.grid(row=1, column=1, sticky="ew", padx=6, pady=(6, 0))
        self.var_quadro = tk.IntVar(value=0)
        self.escala_tempo = ttk.Scale(linha, from_=0, to=1, variable=self.var_quadro,
                                      command=lambda _v: self._agendar_quadro())
        self.escala_tempo.pack(side="left", fill="x", expand=True)
        self.lbl_tempo = ttk.Label(linha, width=8)
        self.lbl_tempo.pack(side="left", padx=6)

        linha = ttk.Frame(f)
        linha.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(linha, text="Zoom:").pack(side="left")
        ttk.Button(linha, text="−", width=3,
                   command=lambda: self._mudar_zoom(-1)).pack(side="left", padx=(4, 0))
        self.lbl_zoom = ttk.Label(linha, width=6, anchor="center")
        self.lbl_zoom.pack(side="left")
        ttk.Button(linha, text="+", width=3,
                   command=lambda: self._mudar_zoom(+1)).pack(side="left")
        ttk.Label(linha, foreground="#555",
                  text="  Ctrl + roda do mouse: zoom | arraste com o botão direito para mover"
                  ).pack(side="left")

        area = ttk.Frame(f)
        area.grid(row=3, column=0, columnspan=2, pady=8, sticky="nsew")
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=1)
        self.tela = tk.Canvas(area, width=self.LARG_MAX, height=self.ALT_MAX, bg="#222",
                              highlightthickness=0, cursor="hand2")
        rol_v = ttk.Scrollbar(area, orient="vertical", command=self.tela.yview)
        rol_h = ttk.Scrollbar(area, orient="horizontal", command=self.tela.xview)
        self.tela.configure(yscrollcommand=rol_v.set, xscrollcommand=rol_h.set)
        self.tela.grid(row=0, column=0, sticky="nsew")
        self.tela.bind("<Configure>", self._tela_mudou)
        self._tam_tela = (self.LARG_MAX, self.ALT_MAX)
        self._pendente_tela = None
        rol_v.grid(row=0, column=1, sticky="ns")
        rol_h.grid(row=1, column=0, sticky="ew")
        self._ligar_mouse()
        self.tela.bind("<Control-MouseWheel>", self._zoom_roda)
        self.tela.bind("<MouseWheel>", lambda e: self.tela.yview_scroll(-e.delta // 120, "units"))
        self.tela.bind("<Shift-MouseWheel>",
                       lambda e: self.tela.xview_scroll(-e.delta // 120, "units"))
        self.tela.bind("<ButtonPress-3>", lambda e: self.tela.scan_mark(e.x, e.y))
        self.tela.bind("<B3-Motion>", lambda e: self.tela.scan_dragto(e.x, e.y, gain=1))

        self.lbl_ajuda = ttk.Label(f, wraplength=self.LARG_MAX, justify="left")
        self.lbl_ajuda.grid(row=4, column=0, columnspan=2, sticky="w")

        self._montar_rodape(f)
        self.protocol("WM_DELETE_WINDOW", self._fechar)

        self._pendente = None
        self._abrir_video()

    def _vista(self) -> tuple:
        """Tamanho atual da área do vídeo (acompanha a janela)."""
        return self._tam_tela

    def _tela_mudou(self, evento):
        if (evento.width, evento.height) == self._tam_tela or evento.width < 50:
            return
        self._tam_tela = (evento.width, evento.height)
        self.lbl_ajuda.config(wraplength=max(300, evento.width))
        if self._pendente_tela:
            self.after_cancel(self._pendente_tela)
        self._pendente_tela = self.after(120, self._redesenhar_tela)

    def _redesenhar_tela(self):
        self._pendente_tela = None
        if getattr(self, "quadro", None) is not None:
            self._desenhar()

    def _ligar_mouse(self):
        self.tela.bind("<Button-1>", self._clicar)

    def _montar_rodape(self, f):
        ttk.Label(f, text="Marcações (sempre a MESMA pessoa; clique nela em vários momentos do vídeo):"
                  ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 2))
        self.faixa = ttk.Frame(f)
        self.faixa.grid(row=6, column=0, columnspan=2, sticky="w")

        botoes = ttk.Frame(f)
        botoes.grid(row=7, column=0, columnspan=2, sticky="e", pady=(8, 0))
        ttk.Button(botoes, text="Limpar escolhidos", command=self._limpar).pack(side="left")
        ttk.Button(botoes, text="Concluir", command=self._fechar).pack(side="left", padx=(6, 0))

        for img in self.app.miniaturas_ref:  # mostra o que já estava escolhido
            self._mostrar_miniatura(img)

    def _detectar_rostos(self):
        return tr.rostos_para_escolha(self.quadro, self.app.detector_escolha,
                                      self.app.reconhecedor)

    # --------------------------------------------------------------- vídeo e quadro

    def _abrir_video(self):
        if self.leitor is not None:
            self.leitor.close()
        caminho = next(v for v in self.videos if v.name == self.var_video.get())
        self.leitor = tr.imageio.get_reader(str(caminho))
        meta = self.leitor.get_meta_data()
        self.fps = meta.get("fps") or 30
        try:
            n = self.leitor.count_frames()
        except Exception:
            n = int((meta.get("duration") or 1) * self.fps)
        self.n_quadros = max(1, n)
        self.escala_tempo.configure(to=self.n_quadros - 1)
        self.var_quadro.set(0)
        self._mostrar_quadro()

    def _agendar_quadro(self):
        # espera o usuário soltar/parar o controle antes de decodificar o quadro
        if self._pendente:
            self.after_cancel(self._pendente)
        self._pendente = self.after(150, self._mostrar_quadro)

    def _mostrar_quadro(self):
        self._pendente = None
        idx = int(self.var_quadro.get())
        seg = idx / self.fps
        self.lbl_tempo.config(text=f"{int(seg // 60)}:{seg % 60:04.1f}")
        try:
            self.quadro = tr.np.ascontiguousarray(self.leitor.get_data(idx))
        except Exception:
            return
        self.rostos = self._detectar_rostos()
        self._desenhar()

    # zoom: múltiplos do tamanho que cabe na janela, até 4x o tamanho real do vídeo
    NIVEIS_ZOOM = [1, 1.5, 2, 3, 4, 6, 8]

    def _zoom_maximo(self) -> float:
        alt, larg = self.quadro.shape[:2]
        vl, va = self._vista()
        ajuste = min(vl / larg, va / alt)
        return max(1.0, 4.0 / ajuste)

    def _mudar_zoom(self, passo, foco=None):
        niveis = [z for z in self.NIVEIS_ZOOM if z <= self._zoom_maximo()]
        atual = min(range(len(niveis)), key=lambda i: abs(niveis[i] - self.zoom))
        novo = niveis[max(0, min(len(niveis) - 1, atual + passo))]
        if novo == self.zoom:
            return
        # mantém o mesmo ponto da imagem sob o mouse (ou no centro da tela)
        fx, fy = foco if foco else (self._vista()[0] / 2, self._vista()[1] / 2)
        px = self.tela.canvasx(fx) / self.escala
        py = self.tela.canvasy(fy) / self.escala
        self.zoom = novo
        self._desenhar()
        alt, larg = self.quadro.shape[:2]
        w, h = larg * self.escala, alt * self.escala
        self.tela.xview_moveto(max(0.0, (px * self.escala - fx) / w))
        self.tela.yview_moveto(max(0.0, (py * self.escala - fy) / h))

    def _zoom_roda(self, evento):
        self._mudar_zoom(+1 if evento.delta > 0 else -1, (evento.x, evento.y))

    def _desenhar(self):
        from PIL import Image, ImageTk
        alt, larg = self.quadro.shape[:2]
        vl, va = self._vista()
        ajuste = min(vl / larg, va / alt)
        self.zoom = min(self.zoom, self._zoom_maximo())
        self.escala = ajuste * self.zoom
        img = Image.fromarray(self.quadro).resize(
            (int(larg * self.escala), int(alt * self.escala)), Image.LANCZOS)
        self.foto = ImageTk.PhotoImage(img)
        self.tela.delete("all")
        self.tela.config(scrollregion=(0, 0, img.width, img.height))
        self.tela.create_image(0, 0, image=self.foto, anchor="nw")
        self.lbl_zoom.config(text=f"{self.zoom * 100:.0f}%")
        self._desenhar_sobreposicao(larg, alt)

    def _desenhar_sobreposicao(self, larg, alt):
        validos = 0
        for i, r in enumerate(self.rostos, 1):
            x1, y1, x2, y2 = [v * self.escala for v in r["caixa"]]
            if r["verificavel"]:
                validos += 1
                self.tela.create_rectangle(x1, y1, x2, y2, outline="#3c3", width=3)
                self.tela.create_text(x1 + 4, y1 - 4, text=str(i), anchor="sw",
                                      fill="#3c3", font=("Segoe UI", 12, "bold"))
            else:
                self.tela.create_rectangle(x1, y1, x2, y2, outline="#999", width=2, dash=(4, 3))
        # marcações já feitas neste quadro aparecem em azul
        for j, caixa in self.app.marcacoes.get(self.var_video.get(), []):
            if j == int(self.var_quadro.get()):
                x1, y1, x2, y2 = [v * self.escala for v in caixa]
                self.tela.create_rectangle(x1 - 3, y1 - 3, x2 + 3, y2 + 3, outline="#39f", width=3)
        if self.rostos:
            ajuda = ("Clique no rosto da pessoa que NÃO deve ser tarjada. Repita em vários "
                     "momentos do vídeo: cada clique libera o trecho em que o programa "
                     "consegue acompanhar esse rosto sem dúvida.")
        else:
            ajuda = "Nenhum rosto detectado neste momento. Mova o controle para outro trecho."
        if len(self.rostos) > validos:
            ajuda += ("\nMoldura verde: também é reconhecido em outros trechos. Moldura cinza: "
                      "só no trecho acompanhado a partir do clique.")
        ajuda += f"\nTamanho real do vídeo: {larg} x {alt} pixels."
        self.lbl_ajuda.config(text=ajuda)

    def _motivo_cinza(self, r) -> str:
        """Por que um rosto não pode ser usado como referência (em palavras simples)."""
        alt, larg = self.quadro.shape[:2]
        x1, y1, x2, y2 = r["caixa"]
        menor = int(min(x2 - x1, y2 - y1))
        if menor < tr.TAMANHO_MIN_VERIFICAVEL:
            return (f"O rosto tem só {menor} pixels no vídeo original (o mínimo é "
                    f"{tr.TAMANHO_MIN_VERIFICAVEL}). Com tão poucos pixels, o programa não "
                    "consegue diferenciar uma pessoa de outra com segurança.\n\n"
                    "Procure um momento em que a pessoa esteja mais perto da câmera.")
        if not tr.verificavel(r["caixa"], larg, alt):
            return ("O rosto está encostado na borda do vídeo e pode estar cortado.\n\n"
                    "Procure um momento em que ele apareça inteiro, longe da borda.")
        return ("O programa não conseguiu localizar com precisão os olhos, o nariz e a boca "
                "(imagem borrada, rosto de lado ou coberto).\n\n"
                "Procure um momento em que o rosto esteja de frente e nítido.")

    # --------------------------------------------------------------- escolha

    def _clicar(self, evento):
        from PIL import Image
        x = self.tela.canvasx(evento.x) / self.escala
        y = self.tela.canvasy(evento.y) / self.escala
        for r in self.rostos:
            x1, y1, x2, y2 = r["caixa"]
            if not (x1 <= x <= x2 and y1 <= y <= y2):
                continue
            if r["verificavel"]:
                # rosto nítido: além da marcação, vira referência para o reconhecimento
                if self.app.referencias:
                    s = tr.semelhanca(self.app.reconhecedor, r["assinatura"],
                                      self.app.referencias)
                    if s < SEMELHANCA_MESMA_PESSOA and not messagebox.askyesno(
                            "Parece outra pessoa",
                            "Este rosto parece pouco com os que já foram escolhidos "
                            f"(semelhança {s:.2f}).\n\nSe for outra pessoa, ELA TAMBÉM ficará "
                            "sem tarja. Só é possível deixar sem tarja uma pessoa por vez "
                            "com segurança.\n\nAdicionar mesmo assim?",
                            icon="warning", default="no", parent=self):
                        return
                self.app.referencias.append(r["assinatura"])
            elif not self.avisou_manual:
                if not messagebox.askokcancel(
                        "Marcar rosto manualmente",
                        self._motivo_cinza(r).split("\n\n")[0] + "\n\n"
                        "Você pode marcá-lo manualmente: o programa deixa esse rosto sem tarja "
                        "no trecho em que consegue acompanhá-lo sem dúvida a partir deste "
                        "momento (para trás e para frente). Quando outro rosto chega perto ou "
                        "a imagem treme, ele volta a ser tarjado.\n\n"
                        "Use o zoom para ter certeza de que é a pessoa certa e clique nela "
                        "em vários momentos do vídeo.",
                        parent=self):
                    return
                self.avisou_manual = True
            self.app.marcacoes.setdefault(self.var_video.get(), []).append(
                (int(self.var_quadro.get()), tuple(float(v) for v in r["caixa"])))
            a, b, c, d = [int(v) for v in r["caixa"]]
            mini = Image.fromarray(self.quadro[max(0, b):d, max(0, a):c]).resize((44, 54))
            self.app.miniaturas_ref.append(mini)
            self._mostrar_miniatura(mini)
            self.app._atualizar_excecao()
            self._desenhar()
            return

    def _mostrar_miniatura(self, mini):
        from PIL import ImageTk
        foto = ImageTk.PhotoImage(mini)
        self.miniaturas.append(foto)
        ttk.Label(self.faixa, image=foto).pack(side="left", padx=2)
        filhos = self.faixa.winfo_children()
        for w in filhos[:-10]:  # mostra só as 10 últimas
            w.destroy()

    def _limpar(self):
        self.app._limpar_referencias()
        for w in self.faixa.winfo_children():
            w.destroy()
        self.miniaturas.clear()
        self._desenhar()

    def _fechar(self):
        if self.leitor is not None:
            self.leitor.close()
        self.grab_release()
        self.destroy()


def principal():
    """Sem argumentos abre a janela. Com argumentos, roda como no terminal
    (ex.: Tarjamento.exe pasta -o saida), útil para testar o executável."""
    import sys
    if len(sys.argv) > 1:
        if sys.stdout is None:  # executável sem console: grava as mensagens num arquivo
            sys.stdout = sys.stderr = open(PASTA_APP / "tarjamento_log.txt", "w",
                                           encoding="utf-8", buffering=1)
        tr.main()
        return
    for pasta in ("entrada", "saida"):
        (PASTA_APP / pasta).mkdir(exist_ok=True)
    App().mainloop()


class JanelaArea(JanelaEscolha):
    """Desenha, com um laço, áreas do vídeo em que nenhum rosto será tarjado."""

    TITULO = "Desenhar área sem tarja"
    ROTULO_LISTA = "Áreas sem tarja deste vídeo:"
    NOME_ITEM = "Área"
    AREA_MINIMA = 100  # px² no vídeo original: evita áreas criadas por um clique sem querer

    def _ligar_mouse(self):
        self.laco = []
        self.tela.configure(cursor="crosshair")
        self.tela.bind("<ButtonPress-1>", self._laco_inicio)
        self.tela.bind("<B1-Motion>", self._laco_mover)
        self.tela.bind("<ButtonRelease-1>", self._laco_fim)

    def _montar_rodape(self, f):
        ttk.Label(f, text=self.ROTULO_LISTA).grid(row=5, column=0, columnspan=2,
                                                               sticky="w", pady=(8, 2))
        self.lista = tk.Listbox(f, height=4, exportselection=False)
        self.lista.grid(row=6, column=0, columnspan=2, sticky="ew")
        self.lista.bind("<<ListboxSelect>>", lambda _e: self._desenhar())
        botoes = ttk.Frame(f)
        botoes.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(botoes, text="Começa aqui", command=lambda: self._definir("inicio")
                   ).pack(side="left")
        ttk.Button(botoes, text="Termina aqui", command=lambda: self._definir("fim")
                   ).pack(side="left", padx=(6, 0))
        ttk.Button(botoes, text="Remover área", command=self._remover).pack(side="left",
                                                                            padx=(6, 0))
        ttk.Button(botoes, text="Concluir", command=self._fechar).pack(side="right")

    def _detectar_rostos(self):
        # só para mostrar quais rostos caem dentro da área (sem reconhecimento facial)
        caixas, _ = tr.detectar(self.app.detector_escolha, self.quadro, 0.3, False)
        return [{"caixa": c, "verificavel": False} for c in caixas]

    def _abrir_video(self):
        super()._abrir_video()
        self._atualizar_lista()

    # --------------------------------------------------------------- áreas
    def _areas(self) -> list:
        return self.app.areas.setdefault(self.var_video.get(), [])

    def _tempo(self, quadro) -> str:
        seg = quadro / self.fps
        return f"{int(seg // 60)}:{seg % 60:04.1f}"

    def _atualizar_lista(self, selecionar=None):
        self.lista.delete(0, "end")
        for n, a in enumerate(self._areas(), 1):
            self.lista.insert("end", f"{self.NOME_ITEM} {n}: de {self._tempo(a['inicio'])} "
                                     f"até {self._tempo(a['fim'])}")
        if selecionar is not None:
            self.lista.selection_set(selecionar)
        self._avisar_app()

    def _avisar_app(self):
        self.app._atualizar_excecao()

    def _selecionada(self):
        sel = self.lista.curselection()
        if sel:
            return sel[0]
        return len(self._areas()) - 1 if self._areas() else None

    def _definir(self, campo):
        n = self._selecionada()
        if n is None:
            messagebox.showinfo(self.TITULO, "Desenhe primeiro, com o mouse.", parent=self)
            return
        a, agora = self._areas()[n], int(self.var_quadro.get())
        a[campo] = agora
        if a["inicio"] > a["fim"]:  # mantém o intervalo coerente
            a["fim" if campo == "inicio" else "inicio"] = agora
        self._atualizar_lista(n)
        self._desenhar()

    def _remover(self):
        n = self._selecionada()
        if n is not None:
            del self._areas()[n]
            self._atualizar_lista()
            self._desenhar()

    def _laco_inicio(self, e):
        self.laco = [(self.tela.canvasx(e.x), self.tela.canvasy(e.y))]

    def _laco_mover(self, e):
        if not self.laco:
            return
        x, y = self.tela.canvasx(e.x), self.tela.canvasy(e.y)
        self.tela.create_line(*self.laco[-1], x, y, fill="#fa0", width=2, tags="laco")
        self.laco.append((x, y))

    def _laco_fim(self, _e):
        pontos = [(x / self.escala, y / self.escala) for x, y in self.laco]
        self.laco = []
        self.tela.delete("laco")
        if len(pontos) < 3:
            return
        alt, larg = self.quadro.shape[:2]
        pontos = [(min(larg - 1, max(0, round(x))), min(alt - 1, max(0, round(y))))
                  for x, y in pontos]
        area = abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2)
                       in zip(pontos, pontos[1:] + pontos[:1]))) / 2
        if area < self.AREA_MINIMA:
            return
        self._areas().append({"pontos": pontos, "inicio": 0, "fim": self.n_quadros - 1})
        self._atualizar_lista(len(self._areas()) - 1)
        self._desenhar()

    def _desenhar_sobreposicao(self, larg, alt):
        agora = int(self.var_quadro.get())
        sel = self._selecionada()
        ativas = []
        for n, a in enumerate(self._areas()):
            pts = [v * self.escala for p in a["pontos"] for v in p]
            ativa = a["inicio"] <= agora <= a["fim"]
            if ativa:
                ativas.append(a)
            self.tela.create_polygon(*pts, fill="", width=4 if n == sel else 2,
                                     outline="#fa0" if ativa else "#888",
                                     dash=() if ativa else (5, 4))
            x0, y0 = a["pontos"][0]
            self.tela.create_text(x0 * self.escala + 4, y0 * self.escala + 4, anchor="nw",
                                  text=f"Área {n + 1}" + ("" if ativa else " (fora do período)"),
                                  fill="#fa0" if ativa else "#bbb",
                                  font=("Segoe UI", 10, "bold"))
        prontas = tr.preparar_areas(ativas, larg, alt) if ativas else []
        livres = 0
        for r in self.rostos:
            x1, y1, x2, y2 = [v * self.escala for v in r["caixa"]]
            if prontas and tr.na_area(r["caixa"], agora, prontas):
                livres += 1
                self.tela.create_rectangle(x1, y1, x2, y2, outline="#3c3", width=3)
            else:
                self.tela.create_rectangle(x1, y1, x2, y2, outline="#e33", width=2, dash=(4, 3))
        ajuda = ("Desenhe a área segurando o botão esquerdo do mouse (laço). Depois use "
                 "\"Começa aqui\" e \"Termina aqui\" para definir o período, movendo o "
                 "controle de tempo. Por padrão, a área vale para o vídeo todo.\n"
                 "Neste momento: rostos com moldura VERDE ficarão sem tarja; com moldura "
                 f"VERMELHA serão tarjados ({livres} livre(s), {len(self.rostos) - livres} "
                 "tarjado(s)).\nAtenção: QUALQUER rosto dentro da área fica sem tarja, "
                 "inclusive o de uma criança que passar por ali.")
        self.lbl_ajuda.config(text=ajuda)


class JanelaTarja(JanelaArea):
    """Desenha retângulos que SEMPRE recebem o efeito no período escolhido (tarja manual),
    para rostos que o detector não encontra (ex.: de perfil)."""

    TITULO = "Tarja manual"
    ROTULO_LISTA = "Retângulos de tarja manual deste vídeo:"
    NOME_ITEM = "Tarja"

    def _ligar_mouse(self):
        self.inicio_ret = None
        self.tela.configure(cursor="crosshair")
        self.tela.bind("<ButtonPress-1>", self._ret_inicio)
        self.tela.bind("<B1-Motion>", self._ret_mover)
        self.tela.bind("<ButtonRelease-1>", self._ret_fim)

    def _detectar_rostos(self):
        # mesma sensibilidade do processamento: mostra o que o programa já vai tarjar
        caixas, _ = tr.detectar(self.app.detector_escolha, self.quadro, 0.2,
                                self.app.var_bordas.get())
        return [{"caixa": c, "verificavel": False} for c in caixas]

    def _areas(self) -> list:
        return self.app.tarjas.setdefault(self.var_video.get(), [])

    def _avisar_app(self):
        self.app._atualizar_tarja()

    def _ret_inicio(self, e):
        self.inicio_ret = (self.tela.canvasx(e.x), self.tela.canvasy(e.y))

    def _ret_mover(self, e):
        if not self.inicio_ret:
            return
        self.tela.delete("ret")
        self.tela.create_rectangle(*self.inicio_ret, self.tela.canvasx(e.x),
                                   self.tela.canvasy(e.y), outline="#c3f", width=2,
                                   dash=(4, 3), tags="ret")

    def _ret_fim(self, e):
        if not self.inicio_ret:
            return
        (x1, y1), x2, y2 = self.inicio_ret, self.tela.canvasx(e.x), self.tela.canvasy(e.y)
        self.inicio_ret = None
        self.tela.delete("ret")
        alt, larg = self.quadro.shape[:2]
        x1, x2 = sorted(min(larg, max(0, round(v / self.escala))) for v in (x1, x2))
        y1, y2 = sorted(min(alt, max(0, round(v / self.escala))) for v in (y1, y2))
        if (x2 - x1) * (y2 - y1) < self.AREA_MINIMA:
            return
        self._areas().append({"caixa": (x1, y1, x2, y2), "inicio": 0,
                              "fim": self.n_quadros - 1})
        self._atualizar_lista(len(self._areas()) - 1)
        self._desenhar()

    def _desenhar_sobreposicao(self, larg, alt):
        agora = int(self.var_quadro.get())
        sel = self._selecionada()
        for r in self.rostos:  # rostos que o programa já encontra (serão tarjados)
            x1, y1, x2, y2 = [v * self.escala for v in r["caixa"]]
            self.tela.create_rectangle(x1, y1, x2, y2, outline="#999", width=2, dash=(4, 3))
        ativos = 0
        for n, t in enumerate(self._areas()):
            x1, y1, x2, y2 = [v * self.escala for v in t["caixa"]]
            ativa = t["inicio"] <= agora <= t["fim"]
            ativos += ativa
            self.tela.create_rectangle(x1, y1, x2, y2, width=4 if n == sel else 2,
                                       outline="#c3f" if ativa else "#888",
                                       dash=() if ativa else (5, 4))
            self.tela.create_text(x1 + 3, y1 - 3, anchor="sw",
                                  text=f"Tarja {n + 1}" + ("" if ativa else " (fora do período)"),
                                  fill="#c3f" if ativa else "#bbb",
                                  font=("Segoe UI", 10, "bold"))
        ajuda = ("Moldura CINZA tracejada: rosto que o programa já encontra e vai tarjar "
                 "(aproximado). Se um rosto está SEM moldura, desenhe um retângulo sobre ele "
                 "arrastando com o botão esquerdo do mouse.\n"
                 "Depois use \"Começa aqui\" e \"Termina aqui\" para o período. Por padrão, "
                 "o retângulo vale para o vídeo todo. Se a pessoa se mexe, faça um retângulo "
                 "maior ou vários retângulos em sequência.\n"
                 f"Neste momento: {ativos} tarja(s) manual(is) ativa(s), em roxo.")
        self.lbl_ajuda.config(text=ajuda)


if __name__ == "__main__":
    principal()
