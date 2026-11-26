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

PASTA_APP = Path(__file__).resolve().parent

DESCRICAO_EFEITO = {
    "tarja": "Retângulo preto sobre o rosto. É o mais seguro e o recomendado pelo guia da SME.",
    "mosaico": "Quadradinhos (pixelização). Aceitável, desde que os blocos sejam grandes.",
    "blur": "Desfoque forte. Use intensidade alta: desfoque leve pode ser revertido.",
}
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

        # Execução
        f = ttk.Frame(raiz)
        f.grid(row=3, column=0, sticky="ew", **pad)
        f.columnconfigure(0, weight=1)
        ttk.Checkbutton(f, text="Refazer vídeos que já foram tratados",
                        variable=self.var_sobrescrever).grid(row=0, column=0, sticky="w")
        self.btn_iniciar = ttk.Button(f, text="Tarjar vídeos", command=self._iniciar)
        self.btn_iniciar.grid(row=0, column=1, sticky="e")
        self.btn_abrir = ttk.Button(f, text="Abrir pasta de resultado", command=self._abrir_saida)
        self.btn_abrir.grid(row=0, column=2, sticky="e", padx=(6, 0))

        self.barra = ttk.Progressbar(raiz, maximum=1000)
        self.barra.grid(row=4, column=0, sticky="ew", **pad)
        self.lbl_status = ttk.Label(raiz, text="Pronto.")
        self.lbl_status.grid(row=5, column=0, sticky="w", **pad)

        self.log = tk.Text(raiz, height=9, state="disabled", wrap="word")
        self.log.grid(row=6, column=0, sticky="nsew", **pad)
        raiz.rowconfigure(6, weight=1)

        ttk.Label(raiz, wraplength=600, foreground="#a33",
                  text="Lembrete: a detecção automática pode falhar. Uma segunda pessoa deve "
                       "revisar o vídeo quadro a quadro antes de qualquer uso."
                  ).grid(row=7, column=0, sticky="w", **pad)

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
        )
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


if __name__ == "__main__":
    App().mainloop()
