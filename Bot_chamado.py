#!/usr/bin/env python3
"""
Bot de chamados de T.I. com memória em LOG (sem banco de dados, só biblioteca padrão).

Cada ação vira UMA linha JSON no arquivo de log (append-only). Ao iniciar, o bot
lê o log, valida a cadeia de hashes e monta um índice em memória.

Comandos (use "|" para separar os campos):
  novo ID | título | descrição
  nota ID | texto da nota
  status ID | aberto|em_andamento|aguardando_usuario|resolvido|fechado
  resolver ID | como foi resolvido
  buscar termo
  lista
  verificar
  Qual atualização desse chamado ID?
  ajuda | sair

Variáveis de ambiente (opcionais):
  LOG_DIR       pasta do log (padrão: ./dados)
  LOG_HMAC_KEY  chave secreta para assinar o log (recomendado)
"""
import hashlib
import hmac
import json
import os
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

try:  # .env é opcional (sem instalar nada, usa variáveis do sistema)
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

try:
    import msvcrt  # Windows
except ImportError:
    msvcrt = None
try:
    import fcntl  # Linux/macOS
except ImportError:
    fcntl = None

LOG_DIR = Path(os.getenv("LOG_DIR", "dados"))
LOG_FILE = LOG_DIR / "chamados.log.jsonl"
LOCK_FILE = LOG_DIR / "chamados.lock"
CHAVE = os.getenv("LOG_HMAC_KEY", "").encode() or None
GENESIS = "0" * 64

STATUS_VALIDOS = ("aberto", "em_andamento", "aguardando_usuario", "resolvido", "fechado")
STATUS_COM_SOLUCAO = ("resolvido", "fechado")
ID_REGEX = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
PERGUNTA_REGEX = re.compile(
    r"atualiza[cç][aã]o.*?chamado\s*<?\s*([A-Za-z0-9_-]{1,32})\s*>?", re.IGNORECASE
)
MAX_TEXTO = 5000


class ErroIntegridade(Exception):
    """O log foi alterado, truncado ou corrompido."""


# ----------------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------------
def limpar(texto):
    """Remove caracteres de controle (ex.: ANSI/ESC) antes de imprimir."""
    if texto is None:
        return ""
    return "".join(c for c in str(texto) if c in "\n\t" or c.isprintable())


def validar_id(codigo):
    if not ID_REGEX.match(codigo or ""):
        raise ValueError("ID inválido. Use apenas letras, números, '-' e '_' (máx. 32).")
    return codigo.upper()


def validar_texto(texto, campo, obrigatorio=True):
    texto = (texto or "").strip()
    if obrigatorio and not texto:
        raise ValueError(f"O campo '{campo}' não pode ficar vazio.")
    if len(texto) > MAX_TEXTO:
        raise ValueError(f"O campo '{campo}' excede {MAX_TEXTO} caracteres.")
    return texto


def fmt_data(iso):
    return datetime.fromisoformat(iso).astimezone().strftime("%d/%m/%Y %H:%M")


def _lock(lf):
    if msvcrt:
        lf.seek(0)
        msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
    elif fcntl:
        fcntl.flock(lf, fcntl.LOCK_EX)


def _unlock(lf):
    if msvcrt:
        lf.seek(0)
        msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
    elif fcntl:
        fcntl.flock(lf, fcntl.LOCK_UN)


# ----------------------------------------------------------------------------
# Armazém: log append-only + índice em memória
# ----------------------------------------------------------------------------
class Armazem:
    def __init__(self, caminho=LOG_FILE):
        self.caminho = Path(caminho)
        self.lock_path = self.caminho.with_suffix(".lock")
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self.caminho.touch(exist_ok=True)
        if not self.lock_path.exists() or self.lock_path.stat().st_size == 0:
            self.lock_path.write_bytes(b"0")
        for p in (self.caminho, self.lock_path):
            try:
                os.chmod(p, 0o600)  # só o dono lê/escreve (efeito pleno em Linux/macOS)
            except OSError:
                pass
        self.offset = 0
        self.seq = 0
        self.ultimo_hash = GENESIS
        self.chamados = {}

    # -- integridade ---------------------------------------------------------
    @staticmethod
    def _hash(corpo):
        msg = json.dumps(corpo, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        if CHAVE:
            return hmac.new(CHAVE, msg, hashlib.sha256).hexdigest()
        return hashlib.sha256(msg).hexdigest()

    # -- leitura / indexação ---------------------------------------------------
    def atualizar(self):
        """Lê só o que é novo desde a última leitura e atualiza o índice."""
        with open(self.caminho, "rb") as f:
            f.seek(self.offset)
            while True:
                linha = f.readline()
                if not linha or not linha.endswith(b"\n"):
                    break  # fim, ou linha ainda sendo escrita
                self._aplicar_linha(linha)
                self.offset = f.tell()

    def _aplicar_linha(self, linha):
        n = self.seq + 1
        try:
            ev = json.loads(linha.decode("utf-8"))
            h = ev.pop("hash")
        except (ValueError, KeyError, AttributeError, UnicodeDecodeError):
            raise ErroIntegridade(f"Linha {n}: ilegível ou sem hash.")
        if ev.get("seq") != n:
            raise ErroIntegridade(f"Linha {n}: sequência quebrada (linha removida/inserida?).")
        if ev.get("prev") != self.ultimo_hash:
            raise ErroIntegridade(f"Linha {n}: cadeia de hashes quebrada.")
        if not hmac.compare_digest(self._hash(ev), str(h)):
            raise ErroIntegridade(f"Linha {n}: conteúdo ou assinatura não confere (adulteração?).")
        self._aplicar_evento(ev)
        self.seq = n
        self.ultimo_hash = h

    def _aplicar_evento(self, ev):
        tipo, cod, ts, d = ev.get("tipo"), ev.get("codigo"), ev.get("ts"), ev.get("dados", {})
        if tipo == "novo":
            self.chamados[cod] = {
                "codigo": cod, "titulo": d["titulo"], "descricao": d.get("descricao", ""),
                "status": "aberto", "solucao": None, "criado_em": ts, "atualizado_em": ts,
                "notas": [], "historico": [(ts, None, "aberto")],
            }
            return
        c = self.chamados.get(cod)
        if c is None:
            raise ErroIntegridade(f"Evento '{tipo}' para chamado inexistente ({cod}).")
        if tipo == "nota":
            c["notas"].append((ts, d["texto"]))
        elif tipo == "status":
            c["historico"].append((ts, c["status"], d["novo"]))
            c["status"] = d["novo"]
            if d.get("solucao"):
                c["solucao"] = d["solucao"]
        else:
            raise ErroIntegridade(f"Tipo de evento desconhecido: {tipo!r}")
        c["atualizado_em"] = ts

    # -- escrita -----------------------------------------------------------------
    @contextmanager
    def _exclusivo(self):
        """Trava entre processos: evita duas gravações simultâneas quebrarem a cadeia."""
        with open(self.lock_path, "r+b") as lf:
            _lock(lf)
            try:
                self.atualizar()
                yield
            finally:
                _unlock(lf)

    def _gravar(self, tipo, codigo, dados):
        corpo = {
            "seq": self.seq + 1,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "tipo": tipo,
            "codigo": codigo,
            "dados": dados,
            "prev": self.ultimo_hash,
        }
        # json.dumps escapa \n e aspas: texto do usuário NÃO consegue forjar outra linha no log
        linha = json.dumps({**corpo, "hash": self._hash(corpo)}, ensure_ascii=False) + "\n"
        with open(self.caminho, "ab") as f:
            f.write(linha.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        self.atualizar()

    # -- operações ---------------------------------------------------------------
    def novo(self, codigo, titulo, descricao=""):
        codigo = validar_id(codigo)
        titulo = validar_texto(titulo, "título")
        descricao = validar_texto(descricao, "descrição", obrigatorio=False)
        with self._exclusivo():
            if codigo in self.chamados:
                raise ValueError(f"Chamado {codigo} já existe.")
            self._gravar("novo", codigo, {"titulo": titulo, "descricao": descricao})
        return f"Chamado {codigo} registrado com status 'aberto'."

    def nota(self, codigo, texto):
        codigo = validar_id(codigo)
        texto = validar_texto(texto, "nota")
        with self._exclusivo():
            self._exige(codigo)
            self._gravar("nota", codigo, {"texto": texto})
        return f"Nota adicionada ao chamado {codigo}."

    def status(self, codigo, novo, solucao=None):
        codigo = validar_id(codigo)
        novo = (novo or "").strip().lower()
        if novo not in STATUS_VALIDOS:
            raise ValueError("Status inválido. Opções: " + ", ".join(STATUS_VALIDOS))
        with self._exclusivo():
            c = self._exige(codigo)
            if novo == "resolvido" and not (solucao or c["solucao"]):
                raise ValueError("Para resolver, informe: resolver ID | como foi resolvido")
            antigo = c["status"]
            self._gravar("status", codigo, {"novo": novo, "solucao": solucao})
        return f"Chamado {codigo}: '{antigo}' -> '{novo}'."

    def _exige(self, codigo):
        if codigo not in self.chamados:
            raise LookupError(f"Chamado {codigo} não encontrado.")
        return self.chamados[codigo]

    # -- consultas ---------------------------------------------------------------
    def consultar(self, codigo):
        codigo = validar_id(codigo)
        self.atualizar()
        c = self._exige(codigo)
        out = [
            "=" * 60,
            f"Chamado {c['codigo']} - {limpar(c['titulo'])}",
            f"Status atual : {c['status'].upper()}",
            f"Aberto em    : {fmt_data(c['criado_em'])}",
            f"Última atual.: {fmt_data(c['atualizado_em'])}",
        ]
        if c["descricao"]:
            out.append(f"Descrição    : {limpar(c['descricao'])}")
        out.append("\nNotas:")
        if c["notas"]:
            out += [f"  [{fmt_data(ts)}] {limpar(t)}" for ts, t in c["notas"]]
        else:
            out.append("  (nenhuma nota registrada)")
        if c["status"] in STATUS_COM_SOLUCAO:
            out.append("\nComo foi resolvido:")
            out.append(f"  {limpar(c['solucao']) or '(solução não registrada)'}")
        else:
            out.append("\nSolução: ainda não disponível (chamado não resolvido).")
        out.append("=" * 60)
        return "\n".join(out)

    def listar(self):
        self.atualizar()
        if not self.chamados:
            return "Nenhum chamado cadastrado."
        itens = sorted(self.chamados.values(), key=lambda c: c["atualizado_em"], reverse=True)[:50]
        return "\n".join(f"{c['codigo']:<12} {c['status']:<20} {limpar(c['titulo'])}" for c in itens)

    def buscar(self, termo):
        termo = validar_texto(termo, "termo").lower()
        if len(termo) > 100:
            raise ValueError("Termo muito longo.")
        self.atualizar()
        achados = []
        for c in self.chamados.values():
            texto = " ".join(
                [c["titulo"], c["descricao"], c["solucao"] or ""] + [t for _, t in c["notas"]]
            ).lower()
            if termo in texto:
                achados.append(c)
        if not achados:
            return "Nenhum chamado encontrado."
        return "\n".join(
            f"{c['codigo']:<12} {c['status']:<20} {limpar(c['titulo'])}" for c in achados[:50]
        )


def verificar(arm):
    """Relê o log do zero e valida a cadeia inteira."""
    novo = Armazem(arm.caminho)
    novo.atualizar()
    modo = "HMAC (assinado)" if CHAVE else "SHA-256 simples (sem chave)"
    return f"Log íntegro: {novo.seq} eventos, {len(novo.chamados)} chamados. Modo: {modo}."


# ----------------------------------------------------------------------------
# Interpretador de comandos
# ----------------------------------------------------------------------------
def processar(arm, linha):
    linha = linha.strip()
    if not linha:
        return ""
    m = PERGUNTA_REGEX.search(linha)
    if m:
        return arm.consultar(m.group(1))

    partes = [p.strip() for p in linha.split("|")]
    cabeca = partes[0].split(maxsplit=1)
    cmd = cabeca[0].lower()
    arg = cabeca[1] if len(cabeca) > 1 else ""
    campos = partes[1:]

    def exige(n, uso):
        if len(campos) < n:
            raise ValueError(f"Uso: {uso}")

    if cmd == "novo":
        exige(1, "novo ID | título | descrição")
        return arm.novo(arg, campos[0], campos[1] if len(campos) > 1 else "")
    if cmd == "nota":
        exige(1, "nota ID | texto")
        return arm.nota(arg, campos[0])
    if cmd == "status":
        exige(1, "status ID | novo_status")
        return arm.status(arg, campos[0])
    if cmd == "resolver":
        exige(1, "resolver ID | solução")
        return arm.status(arg, "resolvido", validar_texto(campos[0], "solução"))
    if cmd == "buscar":
        return arm.buscar(arg)
    if cmd == "lista":
        return arm.listar()
    if cmd == "verificar":
        return verificar(arm)
    if cmd in ("ajuda", "help"):
        return __doc__
    raise ValueError("Comando não reconhecido. Digite 'ajuda'.")


def main():
    arm = Armazem()
    try:
        arm.atualizar()
    except ErroIntegridade as e:
        sys.exit(
            f"[ALERTA] Integridade do log comprometida: {e}\n"
            f"Não continue gravando. Preserve uma cópia de {arm.caminho} e investigue."
        )
    if not CHAVE:
        print("[aviso] LOG_HMAC_KEY não definida: o log detecta erros, mas não adulteração deliberada.")
    print(f"Bot de chamados (modo log) pronto: {arm.seq} eventos, {len(arm.chamados)} chamados.")
    print("Digite 'ajuda' ou 'sair'.")
    while True:
        try:
            linha = input("\n> ")
        except (EOFError, KeyboardInterrupt):
            break
        if linha.strip().lower() in ("sair", "exit", "quit"):
            break
        try:
            resp = processar(arm, linha)
            if resp:
                print(resp)
        except (ValueError, LookupError) as e:
            print(f"[!] {e}")
        except ErroIntegridade as e:
            print(f"[ALERTA] {e}")
        except OSError as e:
            print(f"[!] Erro ao acessar o arquivo de log ({type(e).__name__}).")


if __name__ == "__main__":
    main()