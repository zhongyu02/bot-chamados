[README.md]
# 🎫 Bot de Chamados de T.I.

Registre chamados de T.I., guarde notas e status e consulte a solução dos já resolvidos. **Sem banco de dados, sem instalar nada e sem precisar de administrador.**

A memória é um arquivo de log (JSON Lines) protegido por **cadeia de hashes**: se alguém alterar ou apagar uma linha, o bot detecta.

> `Qual atualização desse chamado INC-1042?` → status, notas e, se resolvido, **como foi resolvido**.

## Requisitos

Python 3.8+ (apenas biblioteca padrão). A interface gráfica usa `tkinter`, que já vem com o Python.

## Estrutura

```
├── bot_logs.py    # núcleo + modo terminal
├── bot_gui.py     # interface gráfica
├── .env.example
├── .gitignore
└── README.md
```

Mantenha `bot_gui.py` e `bot_logs.py` na mesma pasta.

## Como usar

```powershell
python .\bot_gui.py     # interface gráfica
python .\bot_logs.py    # modo terminal
```

No Windows use `python` (ou `py`). Em Linux/macOS, `python3`.

### Interface gráfica

Lista de chamados com busca e filtro por status, campo "Qual atualização desse chamado", painel de detalhes e botões **Novo chamado**, **Adicionar nota**, **Alterar status** e **Resolver**. O menu Arquivo tem *Verificar integridade* e *Abrir pasta do log*.

### Modo terminal

Formato: `comando ID | campo 1 | campo 2`

| Comando | O que faz |
|---|---|
| `novo ID \| título \| descrição` | Registra um chamado |
| `nota ID \| texto` | Adiciona uma nota |
| `status ID \| novo_status` | Muda o status |
| `resolver ID \| solução` | Grava a solução e marca como resolvido |
| `Qual atualização desse chamado ID?` | Mostra a situação completa |
| `buscar palavra` | Busca em todo o texto |
| `lista` / `verificar` / `ajuda` / `sair` | Lista, valida o log, ajuda, encerra |

Status: `aberto`, `em_andamento`, `aguardando_usuario`, `resolvido`, `fechado`.
ID: letras, números, `-` e `_` (até 32). Não use `|` dentro dos textos.

```
> novo INC-1042 | VPN não conecta | Erro 809
> resolver INC-1042 | Liberada a porta UDP 4500 no firewall
> Qual atualização desse chamado INC-1042?
Chamado INC-1042 - VPN não conecta
Status atual : RESOLVIDO
...
Como foi resolvido:
  Liberada a porta UDP 4500 no firewall
```

## Configuração

| Variável | Descrição |
|---|---|
| `LOG_DIR` | Pasta do log. Padrão: `./dados` (terminal) e `~/Documents/ChamadosBot` (interface) |
| `LOG_HMAC_KEY` | Chave opcional que assina o log |

**Fixe o `LOG_DIR`:** o padrão do terminal é relativo à pasta onde você abriu o PowerShell. Em outra pasta, o bot cria um log novo e parece "esquecer" tudo.

```powershell
$env:LOG_DIR = "$HOME\Documents\ChamadosBot"
```

O log fica em `LOG_DIR\chamados.log.jsonl`. Faça backup dele.

## Segurança

- **Cadeia de hashes (HMAC opcional):** detecta edição, remoção ou inserção de linhas. Com adulteração, a gravação é bloqueada.
- **JSON no log:** impede forjar linhas de log com quebras de linha.
- **Entradas validadas** e saída sem caracteres de controle.
- **Limites:** sem `LOG_HMAC_KEY`, quem reescrever o arquivo inteiro consegue refazer os hashes. O log não é criptografado e não há autenticação de usuários.
- **Se usar a chave, use sempre a mesma.** Trocar faz o log antigo ser acusado como adulterado.
- Não coloque senhas, tokens ou dados pessoais nas notas e mantenha o log fora de pastas sincronizadas (OneDrive etc.).

## Ao publicar no GitHub

- **Nunca faça commit** de `dados/`, `*.jsonl` ou `.env` (o `.gitignore` já cobre). Confira com `git status`.
- Se algo vazar, apagar o commit não basta: troque as chaves e limpe o histórico.
- Use só dados fictícios em exemplos e prints.

## Problemas comuns

| Sintoma | Solução |
|---|---|
| `Errno 22` ao rodar | Aponte para o arquivo (`python .\bot_logs.py`), não para a pasta |
| `python3` não reconhecido | No Windows use `python` ou `py` |
| Chamados "sumiram" | Defina `LOG_DIR` com caminho absoluto |
| "Integridade do log comprometida" | Log editado ou chave diferente. Copie o arquivo e investigue |
| `No module named tkinter` | Use o modo terminal ou reinstale o Python com tcl/tk |

## Licença

Escolha uma (por exemplo, MIT) e adicione o arquivo `LICENSE`.
