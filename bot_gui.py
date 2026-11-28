#!/usr/bin/env python3
"""
Interface gráfica (tkinter) do bot de chamados em log.

Requisitos: nenhum além do Python (tkinter já vem junto).
Este arquivo precisa ficar na MESMA pasta do bot (bot_logs.py ou Bot_chamado.py).
"""
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

# Caminho ABSOLUTO e fixo para o log (não depende de onde você abre o programa).
os.environ.setdefault("LOG_DIR", str(Path.home() / "Documents" / "ChamadosBot"))


def pedir_chave():
    """Chave HMAC opcional: assina o log para detectar adulteração deliberada."""
    if os.getenv("LOG_HMAC_KEY"):
        return
    raiz = tk.Tk()
    raiz.withdraw()
    chave = simpledialog.askstring(
        "Chave do log (opcional)",
        "Chave secreta para assinar o log.\n\n"
        "ATENÇÃO: use SEMPRE a mesma chave. Se trocar, o log antigo\n"
        "será acusado como adulterado. Deixe em branco para não usar.",
        show="*",
        parent=raiz,
    )
    if chave:
        os.environ["LOG_HMAC_KEY"] = chave
    raiz.destroy()


def importar_nucleo():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    for nome in ("bot_logs", "Bot_chamado"):
        try:
            return __import__(nome)
        except ImportError:
            continue
    raiz = tk.Tk()
    raiz.withdraw()
    messagebox.showerror(
        "Arquivo não encontrado",
        "Não achei bot_logs.py nem Bot_chamado.py na mesma pasta deste programa.",
    )
    raise SystemExit(1)


COR_STATUS = {
    "aberto": "#000000",
    "em_andamento": "#1565c0",
    "aguardando_usuario": "#b26a00",
    "resolvido": "#2e7d32",
    "fechado": "#757575",
}


class Formulario(tk.Toplevel):
    """Janela de formulário genérica. campos = [(chave, rótulo, tipo, extra)]"""

    def __init__(self, pai, titulo, campos):
        super().__init__(pai)
        self.title(titulo)
        self.transient(pai)
        self.resizable(False, False)
        self.resultado = None
        self.widgets = {}

        corpo = ttk.Frame(self, padding=12)
        corpo.pack(fill="both", expand=True)
        primeiro = None
        for i, (chave, rotulo, tipo, extra) in enumerate(campos):
            ttk.Label(corpo, text=rotulo).grid(row=i, column=0, sticky="nw", pady=4, padx=(0, 8))
            if tipo == "entry":
                w = ttk.Entry(corpo, width=52)
            elif tipo == "text":
                w = tk.Text(corpo, width=52, height=7, wrap="word", font=("Segoe UI", 10))
            else:
                w = ttk.Combobox(corpo, values=extra, state="readonly", width=49)
                w.current(0)
            w.grid(row=i, column=1, sticky="ew", pady=4)
            self.widgets[chave] = (tipo, w)
            primeiro = primeiro or w

        botoes = ttk.Frame(corpo)
        botoes.grid(row=len(campos), column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(botoes, text="Salvar", command=self._ok).pack(side="right", padx=(6, 0))
        ttk.Button(botoes, text="Cancelar", command=self.destroy).pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())

        self.grab_set()
        primeiro.focus_set()
        self.wait_window(self)

    def _ok(self):
        self.resultado = {
            k: (w.get("1.0", "end-1c") if tipo == "text" else w.get())
            for k, (tipo, w) in self.widgets.items()
        }
        self.destroy()


class App(tk.Tk):
    def __init__(self, core):
        super().__init__()
        self.core = core
        self.arm = core.Armazem()
        self.atual = None
        self.bloqueado = False
        self.title("Chamados de T.I.")
        self.geometry("1100x650")
        self.minsize(900, 500)
        self._montar()
        if self._sincronizar():
            self._atualizar_lista()
        self.after(5000, self._auto)

    # ------------------------------------------------------------------ UI
    def _montar(self):
        menu = tk.Menu(self)
        arq = tk.Menu(menu, tearoff=0)
        arq.add_command(label="Atualizar (F5)", command=self._recarregar)
        arq.add_command(label="Verificar integridade do log", command=self._verificar)
        arq.add_command(label="Abrir pasta do log", command=self._abrir_pasta)
        arq.add_separator()
        arq.add_command(label="Sair", command=self.destroy)
        menu.add_cascade(label="Arquivo", menu=arq)
        self.config(menu=menu)
        self.bind("<F5>", lambda e: self._recarregar())

        topo = ttk.Frame(self, padding=(10, 10, 10, 4))
        topo.pack(fill="x")
        ttk.Label(topo, text="Qual atualização desse chamado:").pack(side="left")
        self.consulta = tk.StringVar()
        ent = ttk.Entry(topo, textvariable=self.consulta, width=30)
        ent.pack(side="left", padx=6)
        ent.bind("<Return>", lambda e: self._consultar_campo())
        ttk.Button(topo, text="Consultar", command=self._consultar_campo).pack(side="left")

        self.banner = tk.Label(self, text="", fg="white", bg="#b71c1c", anchor="w", padx=10)

        painel = ttk.PanedWindow(self, orient="horizontal")
        painel.pack(fill="both", expand=True, padx=10, pady=6)
        self.painel = painel

        # Esquerda: filtros + lista
        esq = ttk.Frame(painel)
        painel.add(esq, weight=2)
        filtros = ttk.Frame(esq)
        filtros.pack(fill="x", pady=(0, 6))
        self.busca = tk.StringVar()
        self.busca.trace_add("write", lambda *a: self._atualizar_lista())
        ttk.Label(filtros, text="Buscar:").pack(side="left")
        ttk.Entry(filtros, textvariable=self.busca).pack(side="left", fill="x", expand=True, padx=6)
        self.filtro_status = tk.StringVar(value="todos")
        cb = ttk.Combobox(
            filtros, textvariable=self.filtro_status, state="readonly", width=18,
            values=["todos", *self.core.STATUS_VALIDOS],
        )
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self._atualizar_lista())

        quadro = ttk.Frame(esq)
        quadro.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            quadro, columns=("codigo", "status", "titulo"), show="headings", selectmode="browse"
        )
        for col, txt, larg in (("codigo", "Chamado", 130), ("status", "Status", 130), ("titulo", "Título", 260)):
            self.tree.heading(col, text=txt)
            self.tree.column(col, width=larg, anchor="w")
        for st, cor in COR_STATUS.items():
            self.tree.tag_configure(st, foreground=cor)
        sb = ttk.Scrollbar(quadro, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._ao_selecionar)

        # Direita: detalhes + botões
        dir_ = ttk.Frame(painel)
        painel.add(dir_, weight=3)
        botoes = ttk.Frame(dir_)
        botoes.pack(fill="x", pady=(0, 6))
        self.btn_novo = ttk.Button(botoes, text="Novo chamado", command=self.acao_novo)
        self.btn_nota = ttk.Button(botoes, text="Adicionar nota", command=self.acao_nota)
        self.btn_status = ttk.Button(botoes, text="Alterar status", command=self.acao_status)
        self.btn_resolver = ttk.Button(botoes, text="Resolver", command=self.acao_resolver)
        self.botoes_escrita = [self.btn_novo, self.btn_nota, self.btn_status, self.btn_resolver]
        for b in self.botoes_escrita:
            b.pack(side="left", padx=(0, 6))

        quadro2 = ttk.Frame(dir_)
        quadro2.pack(fill="both", expand=True)
        self.detalhe = tk.Text(quadro2, wrap="word", font=("Consolas", 10), state="disabled", padx=8, pady=8)
        sb2 = ttk.Scrollbar(quadro2, orient="vertical", command=self.detalhe.yview)
        self.detalhe.configure(yscrollcommand=sb2.set)
        self.detalhe.pack(side="left", fill="both", expand=True)
        sb2.pack(side="right", fill="y")
        self._set_texto("Selecione um chamado na lista ou digite o ID acima.")

        self.barra = ttk.Label(self, text="", anchor="w", padding=(10, 2))
        self.barra.pack(fill="x", side="bottom")

    # ------------------------------------------------------------ utilidades
    def _set_texto(self, texto):
        self.detalhe.configure(state="normal")
        self.detalhe.delete("1.0", "end")
        self.detalhe.insert("1.0", texto)
        self.detalhe.configure(state="disabled")

    def _atualizar_barra(self, msg=None):
        modo = "assinado (HMAC)" if self.core.CHAVE else "SEM assinatura"
        base = (
            f"Log: {self.arm.caminho} | {self.arm.seq} eventos, "
            f"{len(self.arm.chamados)} chamados | {modo}"
        )
        self.barra.configure(text=(f"{msg}   —   {base}" if msg else base))

    def _bloquear(self, motivo):
        if self.bloqueado:
            return
        self.bloqueado = True
        for b in self.botoes_escrita:
            b.state(["disabled"])
        self.banner.configure(text=f"INTEGRIDADE DO LOG COMPROMETIDA: {motivo}  (gravação desativada)")
        self.banner.pack(fill="x", before=self.painel)
        messagebox.showerror(
            "Integridade comprometida",
            f"{motivo}\n\nNão grave mais nada. Faça uma cópia do arquivo de log "
            "para preservar a evidência e investigue.",
            parent=self,
        )

    def _sincronizar(self):
        try:
            self.arm.atualizar()
            return True
        except self.core.ErroIntegridade as e:
            self._bloquear(str(e))
            return False

    def _filtrados(self):
        termo = self.busca.get().strip().lower()
        st = self.filtro_status.get()
        itens = sorted(self.arm.chamados.values(), key=lambda c: c["atualizado_em"], reverse=True)
        saida = []
        for c in itens:
            if st != "todos" and c["status"] != st:
                continue
            if termo:
                texto = " ".join(
                    [c["codigo"], c["titulo"], c["descricao"], c["solucao"] or ""]
                    + [t for _, t in c["notas"]]
                ).lower()
                if termo not in texto:
                    continue
            saida.append(c)
        return saida

    def _atualizar_lista(self, selecionar=None):
        self.tree.delete(*self.tree.get_children())
        for c in self._filtrados():
            self.tree.insert(
                "", "end", iid=c["codigo"],
                values=(c["codigo"], c["status"], self.core.limpar(c["titulo"])),
                tags=(c["status"],),
            )
        alvo = selecionar or self.atual
        if alvo and self.tree.exists(alvo):
            self.tree.selection_set(alvo)
            self.tree.see(alvo)
        self._atualizar_barra()

    def _mostrar(self, codigo):
        try:
            texto = self.arm.consultar(codigo)
            self.atual = self.core.validar_id(codigo)
        except LookupError as e:
            texto, self.atual = str(e), None
        except ValueError as e:
            texto, self.atual = str(e), None
        except self.core.ErroIntegridade as e:
            self._bloquear(str(e))
            return
        self._set_texto(texto)

    # ---------------------------------------------------------------- eventos
    def _ao_selecionar(self, _evento=None):
        sel = self.tree.selection()
        if sel:
            self._mostrar(sel[0])

    def _consultar_campo(self):
        txt = self.consulta.get().strip()
        m = self.core.PERGUNTA_REGEX.search(txt)
        codigo = m.group(1) if m else txt
        if not self._sincronizar():
            return
        self._mostrar(codigo)
        if self.atual and self.tree.exists(self.atual):
            self.tree.selection_set(self.atual)
            self.tree.see(self.atual)

    def _recarregar(self):
        if self._sincronizar():
            self._atualizar_lista()
            if self.atual:
                self._mostrar(self.atual)

    def _auto(self):
        if not self.bloqueado:
            antes = self.arm.seq
            if self._sincronizar() and self.arm.seq != antes:
                self._atualizar_lista()
                if self.atual:
                    self._mostrar(self.atual)
        self.after(5000, self._auto)

    def _verificar(self):
        try:
            messagebox.showinfo("Integridade", self.core.verificar(self.arm), parent=self)
        except self.core.ErroIntegridade as e:
            self._bloquear(str(e))

    def _abrir_pasta(self):
        pasta = str(self.arm.caminho.parent)
        try:
            if sys.platform.startswith("win"):
                os.startfile(pasta)
            elif sys.platform == "darwin":
                subprocess.run(["open", pasta], check=False)
            else:
                subprocess.run(["xdg-open", pasta], check=False)
        except OSError:
            messagebox.showerror("Erro", f"Não consegui abrir a pasta:\n{pasta}", parent=self)

    # ----------------------------------------------------------------- ações
    def _executar(self, fn, codigo=None):
        try:
            msg = fn()
        except (ValueError, LookupError) as e:
            messagebox.showwarning("Atenção", str(e), parent=self)
            return False
        except self.core.ErroIntegridade as e:
            self._bloquear(str(e))
            return False
        except OSError as e:
            messagebox.showerror("Erro", f"Erro ao acessar o log ({type(e).__name__}).", parent=self)
            return False
        self._atualizar_lista(selecionar=codigo)
        if codigo:
            self._mostrar(codigo)
        self._atualizar_barra(msg)
        return True

    def _exige_selecao(self):
        if not self.atual or self.atual not in self.arm.chamados:
            messagebox.showinfo("Selecione um chamado", "Escolha um chamado na lista primeiro.", parent=self)
            return None
        return self.atual

    def acao_novo(self):
        f = Formulario(self, "Novo chamado", [
            ("codigo", "ID do chamado:", "entry", None),
            ("titulo", "Título:", "entry", None),
            ("descricao", "Descrição:", "text", None),
        ])
        if not f.resultado:
            return
        r = f.resultado
        codigo = r["codigo"].strip().upper()
        self._executar(lambda: self.arm.novo(r["codigo"].strip(), r["titulo"], r["descricao"]), codigo=codigo)

    def acao_nota(self):
        cod = self._exige_selecao()
        if not cod:
            return
        f = Formulario(self, f"Nota — {cod}", [("texto", "Nota:", "text", None)])
        if f.resultado:
            self._executar(lambda: self.arm.nota(cod, f.resultado["texto"]), codigo=cod)

    def acao_status(self):
        cod = self._exige_selecao()
        if not cod:
            return
        c = self.arm.chamados[cod]
        valores = [c["status"]] + [s for s in self.core.STATUS_VALIDOS if s != c["status"]]
        f = Formulario(self, f"Status — {cod}", [("novo", "Novo status:", "combo", valores)])
        if not f.resultado:
            return
        novo = f.resultado["novo"]
        if novo == "resolvido" and not c["solucao"]:
            messagebox.showinfo("Solução necessária", "Para marcar como resolvido, informe a solução.", parent=self)
            return self.acao_resolver()
        self._executar(lambda: self.arm.status(cod, novo), codigo=cod)

    def acao_resolver(self):
        cod = self._exige_selecao()
        if not cod:
            return
        f = Formulario(self, f"Resolver — {cod}", [("solucao", "Como foi resolvido:", "text", None)])
        if f.resultado:
            sol = f.resultado["solucao"]
            self._executar(
                lambda: self.arm.status(cod, "resolvido", self.core.validar_texto(sol, "solução")),
                codigo=cod,
            )


def main():
    pedir_chave()
    nucleo = importar_nucleo()
    App(nucleo).mainloop()


if __name__ == "__main__":
    main()